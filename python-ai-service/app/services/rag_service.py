from __future__ import annotations
import os
import json
import logging
import re
import time
import asyncio
from typing import AsyncGenerator, Optional, Any, Dict, List
from pydantic import BaseModel, Field
from google import genai
from google.genai import types as genai_types
from sentence_transformers import SentenceTransformer
from rank_bm25 import BM25Okapi

from db.chroma_client import get_collection
from app.services.prompt_service import (
    build_streaming_system_prompt,
    build_streaming_user_prompt,
    MAX_TOKENS_BY_TOPIC,
)

log = logging.getLogger(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

# The main answer generation stays on the standard Flash model. Classification
# and query-condensation are cheap, low-latency tasks, so they're pinned to
# Flash-Lite by default — it has a noticeably higher free-tier RPM ceiling
# (useful since these two calls fire on almost every turn, competing with the
# main answer call for the same free-tier request budget).
CHAT_MODEL       = os.getenv("GEMINI_CHAT_MODEL", "gemini-2.5-flash")
CLASSIFY_MODEL   = os.getenv("GEMINI_CLASSIFY_MODEL", "gemini-2.5-flash-lite")
CONDENSE_MODEL   = os.getenv("GEMINI_CONDENSE_MODEL", "gemini-2.5-flash-lite")
# Embeddings run locally (sentence-transformers), NOT through Gemini —
# Gemini's free-tier embed_content quota (~100 texts/minute, counted per
# text) makes it unusable for bulk ingestion, and query-time embedding here
# must use the exact same model ingest.py indexed with or every vector
# comparison is meaningless. Keep this identical to LOCAL_EMBEDDING_MODEL
# in ingest.py / .env.
LOCAL_EMBEDDING_MODEL = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
TEMPERATURE = 0.2

# ─────────────────────────────────────────────────────────────────────────────
# PRODUCTION CONFIGURATION SETTINGS
# ─────────────────────────────────────────────────────────────────────────────
RAG_CONFIG = {
    # Total budget for the retrieval phase, timed from BEFORE query condensation
    # so a slow condensation call eats into the same budget instead of being free.
    "latency_circuit_breaker_ms": 450.0,
    # Condensation gets its own hard ceiling so one slow rewrite call can't
    # silently consume the entire retrieval budget before a single Chroma
    # query has even run.
    "condensation_timeout_ms": 200.0,
    "thresholds": {
        "fees_spec":   {"primary": 0.15, "f1": 0.12, "f2": 0.10, "f3": 0.05},
        "generalized": {"primary": 0.22, "f1": 0.18, "f2": 0.15, "f3": 0.10}
    },
    # ── HYBRID RETRIEVAL ─────────────────────────────────────────────────
    # final_score = (semantic_weight * normalized_semantic_score)
    #             + (bm25_weight     * normalized_bm25_score)
    #             + keyword_overlap_boost + metadata_match_boost
    #
    # Both the semantic and BM25 scores are min-max normalized across the
    # candidate pool for a given query before being combined, so the
    # existing threshold values above still apply as a filter on the
    # *combined* score. Re-tune these thresholds against real traffic once
    # hybrid scoring is live — a fused score behaves differently from a
    # raw cosine similarity.
    "hybrid_weights": {"semantic": 0.6, "bm25": 0.4},
    # How long the in-memory BM25 index is reused before being rebuilt from
    # Chroma. Keep this short enough that freshly-ingested data becomes
    # searchable without needing to restart the service.
    "bm25_cache_ttl_sec": 1800.0,
}

COLLEGE_KEYWORDS = {
    "amity":     ["amity"],
    "manipal":   ["manipal", "mahe", "muj"],
    "symbiosis": ["symbiosis", "scdl", "pgdm"],
    "nmims":     ["nmims", "narsee", "ngasce", "cdoe"],
    "dpu":       ["dpu", "d.y. patil", "dy patil"],
    "lpu":       ["lpu", "lovely professional"],
}

METADATA_BRAND_MAP = {
    "nmims": [
        "NMIMS CDOE (Centre for Distance and Online Education)",
        "NMIMS University",
        "NMIMS CDOE",
        "NMIMS Global Access",
        "NMIMS"
    ],
    "amity": [
        "Amity University Online",
        "Amity University",
        "Amity Online",
        "Amity"
    ],
    "manipal": [
        "Online Manipal",
        "Manipal University",
        "Manipal Online",
        "MAHE",
        "Manipal Academy of Higher Education",
        "Manipal University Jaipur",
        "MUJ",
        "Sikkim Manipal University",
        "SMU"
    ],
    "symbiosis": [
        "Symbiosis Centre for Distance Learning (SCDL)",
        "SCDL",
        "Symbiosis SCDL (PGDM)",
        "Symbiosis Online",
        "Symbiosis"
    ],
    "dpu": [
        "DPU Online Pune",
        "DY Patil Online",
        "DPU",
        "Dr. D. Y. Patil Vidyapeeth"
    ],
    "lpu": [
        "LPU Online",
        "Lovely Professional University Online",
        "Lovely Professional University"
    ],
}

DEGREE_SEARCH_LABEL = {
    "BBA":        "BBA bachelor business administration after 12th undergraduate",
    "BCA":        "BCA bachelor computer applications after 12th undergraduate IT computer science programming software",
    "B.Com":      "B.Com bachelor commerce after 12th undergraduate",
    "BA":         "BA bachelor arts journalism mass communication after 12th",
    "B.Sc":       "B.Sc bachelor science data science computer science coding technical software engineering physics engineering technology undergraduate",
    "Integrated": "integrated dual degree program BBA MBA BCA MCA",
    "MBA":        "MBA master business administration postgraduate",
    "PGDM":       "PGDM post graduate diploma management",
    "MCA":        "MCA master computer applications postgraduate",
    "M.Com":      "M.Com master commerce postgraduate",
    "MA":         "MA master arts journalism mass communication postgraduate",
    "M.Sc":       "M.Sc master science data science postgraduate",
    "":           "",
}

_DEGREE_ROOTS = list(DEGREE_SEARCH_LABEL.keys())

def _resolve_degree_label(raw_degree: str) -> str:
    if not raw_degree:
        return ""
    if raw_degree in DEGREE_SEARCH_LABEL:
        return DEGREE_SEARCH_LABEL[raw_degree]
    upper = raw_degree.upper()
    for key in _DEGREE_ROOTS:
        if key and upper.startswith(key.upper()):
            return DEGREE_SEARCH_LABEL[key]
    return raw_degree

RERANK_STOP_WORDS = {
    "the", "a", "an", "for", "of", "in", "to", "and", "is", "are", "with",
    "course", "program", "degree", "fees", "fee", "structure", "total", "online"
}

PROTECTED_TOKENS = set(COLLEGE_KEYWORDS.keys()) | set(DEGREE_SEARCH_LABEL.keys())

_gemini_client = None

def _get_gemini() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set. Get a free key at "
                "https://aistudio.google.com/apikey and add it to your .env file."
            )
        _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    return _gemini_client

# Free-tier Gemini models — especially under public load — return 503
# ("model overloaded") far more often than a paid tier would, in addition
# to the usual 429 rate-limit case. Both are transient and worth one or
# two retries with backoff before giving up.
_TRANSIENT_ERROR_MARKERS = ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "500", "DEADLINE_EXCEEDED")

async def _with_gemini_retry(coro_fn, *args, max_attempts: int = 3, base_delay: float = 1.5, **kwargs):
    """Call an async Gemini SDK function, retrying with exponential backoff
    on transient errors (503 overload, 429 rate limit, 500, timeouts).
    Anything else (bad request, auth failure, etc.) raises immediately."""
    attempt = 0
    while True:
        try:
            return await coro_fn(*args, **kwargs)
        except Exception as e:
            attempt += 1
            is_transient = any(marker in str(e) for marker in _TRANSIENT_ERROR_MARKERS)
            if not is_transient or attempt >= max_attempts:
                raise
            wait = base_delay * (2 ** (attempt - 1))
            log.warning(
                f"[GEMINI TRANSIENT ERROR] attempt {attempt}/{max_attempts} failed: {e}. "
                f"Retrying in {wait:.1f}s."
            )
            await asyncio.sleep(wait)

_local_embedder = None

def _get_local_embedder() -> SentenceTransformer:
    global _local_embedder
    if _local_embedder is None:
        log.info(f"[EMBEDDINGS] Loading local model '{LOCAL_EMBEDDING_MODEL}' for query embedding...")
        _local_embedder = SentenceTransformer(LOCAL_EMBEDDING_MODEL)
    return _local_embedder

async def _embed_query(query_text: str) -> list[float] | None:
    """Embed a single search query with the same local model ingest.py used
    to index the knowledge base. Run in a thread since sentence-transformers'
    .encode() is a blocking, CPU-bound call and would otherwise stall the
    event loop for every retrieval."""
    try:
        model = _get_local_embedder()
        vector = await asyncio.to_thread(model.encode, query_text)
        return vector.tolist()
    except Exception as e:
        log.error(f"[LOCAL QUERY EMBEDDING FAILURE] {e}")
        return None

# ─────────────────────────────────────────────────────────────────────────────
# PYDANTIC SCHEMAS FOR SECURE CLASSIFICATION PARSING
# ─────────────────────────────────────────────────────────────────────────────
class ExtractedProfile(BaseModel):
    education: Optional[str] = None
    experience: Optional[str] = None
    budget: Optional[str] = None
    career_goal: Optional[str] = None

class AdmissionIntent(BaseModel):
    decision: Optional[str] = None
    ready_to_apply: bool

class IntentClassificationSchema(BaseModel):
    extracted_profile: ExtractedProfile
    admission_intent: AdmissionIntent
    topic: str = Field(
        description="Must be one of: fees, eligibility, curriculum, placement, scholarship, specialisations, courses, admission, validity, emi, general"
    )
    degree: Optional[str] = ""
    specialization: Optional[str] = ""
    is_dual: bool

# ─────────────────────────────────────────────────────────────────────────────
# PHASE 4: GPT CLASSIFICATION ENGINE
# ─────────────────────────────────────────────────────────────────────────────
async def classify_intent_and_profile(user_message: str, conversation_history: list) -> dict:
    client = _get_gemini()
    history_context = ""
    for turn in conversation_history[-4:]:
        history_context += f"{turn['role'].upper()}: {turn['content']}\n"

    system_instruction = (
        "You are an admission intent classifier.\n\n"
        "TOPIC DETECTION RULES:\n"
        "- Fees, cost, price, EMI, payment => fees\n"
        "- Eligibility, qualification, marks => eligibility\n"
        "- Syllabus, subjects, semester => curriculum\n"
        "- Placement, salary, recruiter => placement\n"
        "- Scholarship, discount => scholarship\n"
        "- Specialisation, specialization, stream, branch => specialisations\n"
        "- Courses offered, programs available, degrees available => courses\n"
        "- Admission process, how to apply => admission\n"
        "- Degree validity, UGC, recognition => validity\n"
        "- Loan, EMI, installment => emi\n"
        "- Otherwise => general\n\n"
        "If user asks both fees and specialisations together, return topic='specialisations'.\n"
        "12th pass students must only be mapped to UG programs."
    )

    user_payload = f"History:\n{history_context}\nLatest User Message: {user_message}"

    try:
        response = await _with_gemini_retry(
            client.aio.models.generate_content,
            model=CLASSIFY_MODEL,
            contents=user_payload,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.0,
                response_mime_type="application/json",
                response_schema=IntentClassificationSchema,
            ),
            max_attempts=2,
        )
        # .parsed is a Pydantic instance when response_schema is a BaseModel;
        # fall back to manual JSON parsing if the SDK/model version doesn't
        # populate it for some reason.
        parsed = getattr(response, "parsed", None)
        if parsed is not None:
            return parsed.model_dump()
        return IntentClassificationSchema.model_validate_json(response.text).model_dump()
    except Exception as e:
        log.error(f"[PHASE 4 CLASSIFICATION FAILURE] Falling back to baseline state: {e}")
        return {
            "extracted_profile": {"education": "", "experience": "", "budget": "", "career_goal": ""},
            "admission_intent": {"decision": "", "ready_to_apply": False},
            "topic": "general", "degree": "", "specialization": "", "is_dual": False
        }

# ─────────────────────────────────────────────────────────────────────────────
# BM25 KEYWORD INDEX (in-memory, rebuilt periodically from Chroma)
#
# Chroma's vector index only gives us semantic (embedding) search. To get
# true hybrid retrieval we maintain a second, lexical index over the exact
# same corpus using BM25 (a classic TF-IDF-family ranking function that's
# very good at exact term / jargon / code / number matches that embeddings
# can blur — e.g. "toll free number", specific fee figures, exact course
# codes). The index is rebuilt from Chroma on a TTL so newly ingested data
# eventually becomes searchable without a service restart.
# ─────────────────────────────────────────────────────────────────────────────
_bm25_state: dict = {
    "index": None, "ids": [], "docs": [], "metas": [], "id_to_idx": {}, "built_at": 0.0
}

_TOKEN_RE = re.compile(r"[a-z0-9]+")

def _tokenize(text: str) -> list:
    return _TOKEN_RE.findall((text or "").lower())

def _build_bm25_index(collection) -> dict:
    """Pull the full corpus out of Chroma and build an in-memory BM25 index."""
    raw = collection.get(include=["documents", "metadatas"])
    ids   = raw.get("ids", []) or []
    docs  = raw.get("documents", []) or []
    metas = raw.get("metadatas", []) or []
    tokenized_corpus = [_tokenize(d) for d in docs]
    index = BM25Okapi(tokenized_corpus) if tokenized_corpus else None
    state = {
        "index": index,
        "ids": ids,
        "docs": docs,
        "metas": metas,
        "id_to_idx": {doc_id: i for i, doc_id in enumerate(ids)},
        "built_at": time.time(),
    }
    log.info(f"[BM25] Rebuilt keyword index over {len(docs)} chunks.")
    return state

def _get_bm25_index(collection) -> dict:
    """Return the cached BM25 index, rebuilding it if stale or missing."""
    global _bm25_state
    ttl = RAG_CONFIG["bm25_cache_ttl_sec"]
    is_stale = (time.time() - _bm25_state["built_at"]) > ttl
    if _bm25_state["index"] is None or is_stale:
        try:
            _bm25_state = _build_bm25_index(collection)
        except Exception as e:
            log.error(f"[BM25 INDEX BUILD FAILURE] Falling back to semantic-only for this call: {e}")
    return _bm25_state

def _normalize_scores(scores: dict) -> dict:
    """Min-max normalize a dict of id -> raw score into the 0-1 range."""
    if not scores:
        return {}
    values = list(scores.values())
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return {k: 1.0 for k in scores}
    return {k: (v - lo) / (hi - lo) for k, v in scores.items()}

def _bm25_candidates(bm25_state: dict, query_text: str, allowed_ids, top_n: int) -> dict:
    """Return {id: raw_bm25_score} for the top_n BM25 matches (score > 0)."""
    index = bm25_state.get("index")
    if index is None:
        return {}
    tokens = _tokenize(query_text)
    if not tokens:
        return {}
    raw_scores = index.get_scores(tokens)
    ids = bm25_state["ids"]
    scored = [(doc_id, s) for doc_id, s in zip(ids, raw_scores) if s > 0]
    if allowed_ids is not None:
        scored = [pair for pair in scored if pair[0] in allowed_ids]
    scored.sort(key=lambda pair: pair[1], reverse=True)
    return dict(scored[:top_n])

def _keyword_overlap_boost(text: str, query_tokens: set) -> float:
    """Small additive bonus when literal query keywords appear verbatim in the chunk.
    Rewards exact-term matches (fee figures, course codes, phone numbers) that
    BM25 already favors but that we want to reinforce independent of TF-IDF
    weighting quirks on very short chunks."""
    if not query_tokens:
        return 0.0
    matched = (set(_tokenize(text)) & query_tokens) - RERANK_STOP_WORDS
    return min(0.15, 0.05 * len(matched))

def _metadata_match_boost(meta: dict, detected_brands_list: list, degree_part: str) -> float:
    """Small additive bonus when a chunk's own metadata matches the detected
    brand/degree of the query — reinforces structured filters even in
    fallback paths that don't apply a hard `where` clause."""
    boost = 0.0
    univ = (meta.get("university_name") or "").lower()
    for brand_key in detected_brands_list:
        aliases = [a.lower() for a in METADATA_BRAND_MAP.get(brand_key, [])]
        if any(alias in univ for alias in aliases):
            boost += 0.08
            break
    degree_field = (meta.get("degree_type") or meta.get("course_name") or "").lower()
    if degree_part:
        first_tokens = degree_part.lower().split()[:2]
        if any(tok in degree_field for tok in first_tokens):
            boost += 0.04
    return boost

# ─────────────────────────────────────────────────────────────────────────────
# RETRIEVAL ENGINE WITH CASCADE CIRCUIT BREAKER
# ─────────────────────────────────────────────────────────────────────────────
async def retrieve_context(
    query: str,
    state_tracker: dict,
    is_frustrated: bool,
    detected_brands_list: list,
    start_time: float | None = None,
) -> list:
    # FIX: start_time can now be passed in from the caller so the circuit
    # breaker reflects the full retrieval-phase clock (including query
    # condensation), not just the time spent inside this function. Falls
    # back to "now" if called standalone (e.g. in tests) so behavior is
    # unchanged for callers that don't pass it.
    if start_time is None:
        start_time = time.time()
    try:
        collection = get_collection("admission_kb")
        if collection is None:
            log.error("[RAG] DB Connection context degraded on initialization.")
            return []

        bm25_state = _get_bm25_index(collection)

        brands_to_filter = []
        for brand_key in detected_brands_list:
            if brand_key in METADATA_BRAND_MAP:
                brands_to_filter.extend(METADATA_BRAND_MAP[brand_key])

        brand_search_string = "" if not detected_brands_list else " ".join(brands_to_filter)
        where_clause = {"university_name": {"$in": brands_to_filter}} if brands_to_filter else None

        degree_part = _resolve_degree_label(state_tracker.get("degree", ""))
        spec_part = state_tracker.get("specialization", "") or query
        topic_raw = state_tracker.get("topic", "general")

        # PATCH 6: Dynamic Scaling of Depth based on context density
        if topic_raw in ["courses", "specialisations"]:
            n_candidates = 20
        elif topic_raw == "fees":
            n_candidates = 15
        else:
            n_candidates = 12 if is_frustrated else 7

        topic_keywords = {
            "fees": "fee fees cost pricing emi semester annual fee total fee",
            "eligibility": "eligibility qualification marks admission criteria",
            "curriculum": "curriculum syllabus semester subjects modules",
            "placement": "placement recruiter package salary jobs",
            "scholarship": "scholarship concession waiver discount",
            "specialisations": "specialisation specialisations specialization specializations stream branch options available course_specialisation course_specialisations_list",
            "courses": "programs courses degrees available bachelors masters integrated course_summary",
            "admission": "admission process apply application documents admission_step admission_process",
            "validity": "ugc validity government jobs recognition accreditation",
            "emi": "emi loan installment finance monthly payment"
        }
        topic_part = topic_keywords.get(topic_raw, topic_raw)

        structural_part = ""
        if topic_raw == "specialisations":
            structural_part = "course_specialisation course_specialisations_list available specialisations offered streams"
        elif topic_raw == "courses":
            structural_part = "course_summary bachelors masters integrated"

        # Context-Preserved Primary Search String Builder
        search_query = " ".join(filter(None, [brand_search_string, degree_part, spec_part, topic_part, query]))

        def _sync_query_execution(query_embedding: list, where_filter):
            try:
                return collection.query(
                    query_embeddings=[query_embedding],
                    n_results=n_candidates,
                    where=where_filter,
                    include=["documents", "metadatas", "distances"],
                )
            except Exception as ex:
                log.error(f"[RAG DB Query execution failure] {ex}")
                return None

        async def _hybrid_query(query_text: str, where_filter, threshold: float) -> list:
            """
            Fuse semantic (Chroma cosine) + BM25 (lexical) + keyword-overlap +
            metadata-match signals into one ranked candidate list.

                final_score = 0.6 * semantic_score(normalized)
                             + 0.4 * bm25_score(normalized)
                             + keyword_overlap_boost
                             + metadata_match_boost

            Both signal components are min-max normalized across this query's
            own candidate pool before fusing, so a chunk that's the strongest
            available semantic match and a chunk that's the strongest available
            BM25 match are put on a comparable 0-1 scale before weighting.

            The query is embedded explicitly with the same local model
            ingest.py used to index the knowledge base, rather than relying
            on Chroma's built-in query_texts auto-embed — this guarantees
            both sides use the exact same model regardless of whatever
            embedding_function (if any) db/chroma_client.py's collection
            object happens to have attached.
            """
            weights = RAG_CONFIG["hybrid_weights"]

            # ── Semantic candidates (Chroma vector search) ──────────────
            query_vector = await _embed_query(query_text)
            res = await asyncio.to_thread(_sync_query_execution, query_vector, where_filter) if query_vector else None
            semantic_raw, doc_by_id, meta_by_id = {}, {}, {}
            if res and res.get("documents") and res["documents"][0]:
                for doc_id, doc, meta, dist in zip(
                    res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0]
                ):
                    semantic_raw[doc_id] = round(1 - dist, 4)
                    doc_by_id[doc_id] = doc
                    meta_by_id[doc_id] = meta or {}

            # ── BM25 candidates (lexical search), same metadata filter ──
            allowed_ids = None
            if where_filter and "university_name" in where_filter:
                allowed_names = set(where_filter["university_name"].get("$in", []))
                allowed_ids = {
                    doc_id for doc_id, meta in zip(bm25_state.get("ids", []), bm25_state.get("metas", []))
                    if (meta or {}).get("university_name") in allowed_names
                }

            bm25_raw = _bm25_candidates(bm25_state, query_text, allowed_ids, top_n=n_candidates)
            id_to_idx = bm25_state.get("id_to_idx", {})
            for doc_id in bm25_raw:
                if doc_id not in doc_by_id and doc_id in id_to_idx:
                    idx = id_to_idx[doc_id]
                    doc_by_id[doc_id] = bm25_state["docs"][idx]
                    meta_by_id[doc_id] = bm25_state["metas"][idx] or {}

            # ── Fuse ──────────────────────────────────────────────────
            sem_norm  = _normalize_scores(semantic_raw)
            bm25_norm = _normalize_scores(bm25_raw)
            query_tokens = set(_tokenize(query_text)) - RERANK_STOP_WORDS

            combined = []
            for doc_id in (set(sem_norm) | set(bm25_norm)):
                s = sem_norm.get(doc_id, 0.0)
                b = bm25_norm.get(doc_id, 0.0)
                meta = meta_by_id.get(doc_id, {})
                text = doc_by_id.get(doc_id, "")
                kw_boost   = _keyword_overlap_boost(text, query_tokens)
                meta_boost = _metadata_match_boost(meta, detected_brands_list, degree_part)
                final_score = (weights["semantic"] * s) + (weights["bm25"] * b) + kw_boost + meta_boost
                if final_score > threshold:
                    combined.append({
                        "id": doc_id,
                        "text": text,
                        "source": (meta.get("source") or "").lower(),
                        "topic": (meta.get("topic") or "").lower(),
                        "score": round(final_score, 4),
                        "semantic_score": s,
                        "bm25_score": b,
                    })

            combined.sort(key=lambda c: c["score"], reverse=True)
            return combined

        is_fee_query = (topic_raw == "fees")
        threshold_map = RAG_CONFIG["thresholds"]["fees_spec"] if is_fee_query else RAG_CONFIG["thresholds"]["generalized"]

        def check_circuit_breaker() -> bool:
            elapsed_ms = (time.time() - start_time) * 1000.0
            if elapsed_ms > RAG_CONFIG["latency_circuit_breaker_ms"]:
                log.warning(f"[CIRCUIT BREAKER] Execution Budget Exceeded ({elapsed_ms:.2f}ms). Aborting.")
                return True
            return False

        # ─────────────────────────────────────────────────────────────
        # MULTI-BRAND COMPARISON LOOKUPS
        # ─────────────────────────────────────────────────────────────
        if len(detected_brands_list) > 1:
            all_chunks = []
            per_brand_n = 3
            for brand_key in detected_brands_list:
                brand_names = METADATA_BRAND_MAP.get(brand_key, [])
                if not brand_names:
                    continue
                brand_where = {"university_name": {"$in": brand_names}}
                brand_query = " ".join(filter(None, [brand_key, degree_part, topic_part, query]))

                brand_chunks = await _hybrid_query(brand_query, brand_where, threshold_map["f2"])
                all_chunks.extend(brand_chunks[:per_brand_n])
            return all_chunks

        # FALLBACK CASCADES (now hybrid at every stage)
        chunks = await _hybrid_query(search_query, where_clause, threshold_map["primary"])

        if not chunks and where_clause and not check_circuit_breaker():
            log.info("[RAG FALLBACK 1] Primary metadata filter missed. Retrying with unbiased semantic string.")
            unbiased_query = " ".join(filter(None, [degree_part, spec_part, topic_part, query]))
            chunks = await _hybrid_query(unbiased_query, None, threshold_map["primary"])

        if not chunks and not check_circuit_breaker():
            log.info("[RAG FALLBACK 2] Relaxing threshold to f1.")
            chunks = await _hybrid_query(search_query, None, threshold_map["f1"])

        if not chunks and not check_circuit_breaker():
            log.info("[RAG FALLBACK 3] Minimal query at f2 threshold.")
            minimal = " ".join(filter(None, [brand_search_string, degree_part, structural_part, query]))
            chunks = await _hybrid_query(minimal, None, threshold_map["f2"])

        if not chunks and not check_circuit_breaker():
            log.info("[RAG FALLBACK 4] Raw query fallback at f3 threshold.")
            chunks = await _hybrid_query(query, None, threshold_map["f3"])

        log.info(f"[RAG] Retrieved {len(chunks)} chunks in {(time.time() - start_time)*1000:.1f}ms (incl. pre-retrieval phases)")
        return _apply_diversity_rerank(chunks, target_count=5 if is_frustrated else 4)

    except Exception as e:
        log.error(f"[RAG Critical Vector Processing Failure] {e}")
        return []

def _apply_diversity_rerank(chunks: list, target_count: int = 4) -> list:
    if len(chunks) <= 1:
        return chunks
    selected_chunks = [chunks[0]]
    remaining_chunks = chunks[1:]
    while len(selected_chunks) < target_count and remaining_chunks:
        best_candidate = None
        best_score = -1.0
        for candidate in remaining_chunks:
            cand_words = set(candidate["text"].lower().split()) - RERANK_STOP_WORDS
            max_overlap = 0.0
            for selected in selected_chunks:
                sel_words = set(selected["text"].lower().split()) - RERANK_STOP_WORDS
                intersection = cand_words.intersection(sel_words)
                union = cand_words.union(sel_words)
                intersection = {w for w in intersection if w not in PROTECTED_TOKENS}
                overlap = len(intersection) / len(union) if union else 0.0
                if overlap > max_overlap:
                    max_overlap = overlap
            diversity_score = candidate["score"] * (1.0 - max_overlap)
            if diversity_score > best_score:
                best_score = diversity_score
                best_candidate = candidate
        if best_candidate:
            selected_chunks.append(best_candidate)
            remaining_chunks.remove(best_candidate)
        else:
            break
    return selected_chunks

# ─────────────────────────────────────────────────────────────────────────────
# QUERY CONDENSATION LOGIC (FIXES SHORT AMBIGUOUS FOLLOW-UPS)
# ─────────────────────────────────────────────────────────────────────────────
async def _condense_query_with_history(user_message: str, conversation_history: list) -> str:
    """
    Analyzes historical runtime memory turns to enrich short, missing entities
    and synthesize them cleanly into independent vector queries.

    FIX: wrapped in asyncio.wait_for with its own short timeout so a slow
    OpenAI call here can't silently eat the entire retrieval circuit-breaker
    budget before a single Chroma query has run. On timeout, falls back to
    the raw user_message exactly like any other failure path.
    """
    if len(user_message.split()) > 5 or not conversation_history:
        return user_message

    client = _get_gemini()
    history_context = ""
    for turn in conversation_history[-3:]:
        history_context += f"{turn['role'].upper()}: {turn['content']}\n"

    system_instruction = (
        "You are an expert query transformation engine.\n"
        "Your task is to rewrite a short, ambiguous follow-up user prompt into a standalone search query.\n"
        "Look closely at the recent chat history to extract implied subjects, universities, and degrees.\n"
        "Output ONLY the optimized standalone keyword string. Do not introduce phrases like 'Search for'."
    )

    user_payload = f"Chat History Context:\n{history_context}\nShort Follow-up: {user_message}"

    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=CONDENSE_MODEL,
                contents=user_payload,
                config=genai_types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.0,
                    max_output_tokens=40,
                ),
            ),
            timeout=RAG_CONFIG["condensation_timeout_ms"] / 1000.0,
        )
        rewritten = (response.text or "").strip()
        if not rewritten:
            return user_message
        log.info(f"[QUERY REWRITER] Transformed '{user_message}' -> '{rewritten}'")
        return rewritten
    except asyncio.TimeoutError:
        log.warning(
            f"[QUERY REWRITER TIMEOUT] Exceeded {RAG_CONFIG['condensation_timeout_ms']}ms budget. "
            f"Falling back to original text."
        )
        return user_message
    except Exception as e:
        log.error(f"[QUERY REWRITER FAILURE] Fallback to original text: {e}")
        return user_message

# ─────────────────────────────────────────────────────────────────────────────
# MAIN STREAM GENERATION SERVICE
# ─────────────────────────────────────────────────────────────────────────────
async def generate_response_stream(
    user_message: str,
    conversation_history: list,
    session_lead: dict,
    colleges_in_context: list | None = None,
) -> AsyncGenerator[str, None]:

    msg_lower = user_message.lower().strip()

    # ── LATENCY OPTIMIZATION: EARLY EXIT FOR ELEMENTARY GREETINGS ──
    if re.match(r"^(hi|hello|hey|greetings|test|hola|good morning|good afternoon)$", msg_lower):
        classified = {
            "extracted_profile": {"education": "", "experience": "", "budget": "", "career_goal": ""},
            "admission_intent": {"decision": "", "ready_to_apply": False},
            "topic": "general", "degree": "", "specialization": "", "is_dual": False
        }
    else:
        classified = await classify_intent_and_profile(user_message, conversation_history)

    staged_lead_updates = {}
    extracted_prof = classified.get("extracted_profile", {})
    for key in ["education", "experience", "budget", "career_goal"]:
        if extracted_prof.get(key) and not session_lead.get(key):
            staged_lead_updates[key] = extracted_prof[key]

    adm_intent = classified.get("admission_intent", {})
    if adm_intent.get("decision") or session_lead.get("decision"):
        staged_lead_updates["decision"] = adm_intent.get("decision") or session_lead.get("decision")

    staged_lead_updates["ready_to_apply"] = (
        adm_intent.get("ready_to_apply", False) or session_lead.get("ready_to_apply", False)
    )
    if classified.get("degree"):
        staged_lead_updates["degree"] = classified["degree"]

    # PATCH 5: Context Lock and Historical Fallback Integration
    state_tracker: dict = {
        "brand": "",
        "degree": classified.get("degree") or session_lead.get("degree") or "",
        "topic": classified.get("topic") or "general",
        "specialization": classified.get("specialization") or "",
        "is_dual": classified.get("is_dual", False),
        "conversion_pipeline": "nudge_academic_call"
    }

    detected_brands_list = [b for b, kw in COLLEGE_KEYWORDS.items() if any(k in msg_lower for k in kw)]
    is_exploring_alternatives = any(k in msg_lower for k in ["other", "another", "else", "different", "any college", "options", "check deeply"])
    is_asking_broad_topic = state_tracker["topic"] in ["fees", "placement", "scholarship"] and not detected_brands_list

    if detected_brands_list:
        state_tracker["brand"] = detected_brands_list[0]
        colleges_in_context = detected_brands_list
    elif is_exploring_alternatives:
        state_tracker["brand"] = ""
        colleges_in_context = []
        log.info("[RAG FLOW] Contextual stickiness unlocked via exploration intent.")
    elif conversation_history and not is_asking_broad_topic:
        last_active_brand = None
        for turn in reversed(conversation_history[-6:]):
            turn_text = turn["content"].lower()
            brands_in_turn = [b for b, kw in COLLEGE_KEYWORDS.items() if any(k in turn_text for k in kw)]
            if brands_in_turn:
                last_active_brand = brands_in_turn
                break
        if last_active_brand:
            state_tracker["brand"] = last_active_brand[0]
            colleges_in_context = last_active_brand

    colleges_in_context = colleges_in_context or []
    merged_lead_view = {**session_lead, **staged_lead_updates}

    missing_fields_count = sum(
        1 for field in ["education", "experience", "career_goal", "budget"]
        if not merged_lead_view.get(field)
    )
    is_recommendation_query = any(k in msg_lower for k in ["recommend", "suggest", "which college", "best university", "choose"])
    has_niche_constraints = any(lang in msg_lower for lang in ["tamil", "hindi", "regional", "medium", "language", "lang"])

    frustration_signals = ["i am asking", "confirm", "tell me exactly", "just tell", "already asked", "repeat", "but i am", "check deeply"]
    is_frustrated = any(sig in msg_lower for sig in frustration_signals)

    if is_recommendation_query and missing_fields_count >= 2 and not has_niche_constraints:
        context_chunks = []
        state_tracker["retrieval_confidence"] = "LOW"
    else:
        # FIX: retrieval_phase_start is captured BEFORE condensation runs, and
        # passed through to retrieve_context so the circuit breaker's 450ms
        # budget reflects the full retrieval phase end-to-end, not just the
        # time spent inside retrieve_context after condensation already ran.
        retrieval_phase_start = time.time()
        optimized_search_query = await _condense_query_with_history(user_message, conversation_history)
        context_chunks = await retrieve_context(
            optimized_search_query, state_tracker, is_frustrated, colleges_in_context,
            start_time=retrieval_phase_start,
        )

    if "retrieval_confidence" not in state_tracker:
        if not context_chunks:
            state_tracker["retrieval_confidence"] = "LOW"
        else:
            top_score = context_chunks[0].get("score", 0.0)
            if top_score >= 0.22:
                state_tracker["retrieval_confidence"] = "HIGH"
            elif top_score >= 0.12:
                state_tracker["retrieval_confidence"] = "MEDIUM"
            else:
                state_tracker["retrieval_confidence"] = "LOW"

    state_tracker["use_rag_explanations"] = state_tracker["topic"] in ["fees", "curriculum", "placement", "general"]

    system_prompt = build_streaming_system_prompt(
        merged_lead_view, colleges_in_context, is_frustrated, state_tracker
    )
    user_prompt = build_streaming_user_prompt(
        user_message, context_chunks, colleges_in_context
    )

    # Gemini has no "system" role in the message list — the system prompt goes
    # into config.system_instruction instead, and roles are "user" / "model"
    # (not "user" / "assistant"). Map the existing history accordingly.
    _ROLE_MAP = {"assistant": "model", "user": "user"}
    contents = []
    for turn in conversation_history[-6:]:
        contents.append(genai_types.Content(
            role=_ROLE_MAP.get(turn["role"], "user"),
            parts=[genai_types.Part.from_text(text=turn["content"])],
        ))
    contents.append(genai_types.Content(
        role="user",
        parts=[genai_types.Part.from_text(text=user_prompt)],
    ))

    topic = state_tracker.get("topic", "general")
    max_tok = MAX_TOKENS_BY_TOPIC.get(topic, 320)

    client = _get_gemini()
    full_text = ""

    async def _open_stream():
        return await client.aio.models.generate_content_stream(
            model=CHAT_MODEL,
            contents=contents,
            config=genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                max_output_tokens=max_tok,
                temperature=TEMPERATURE,
            ),
        )

    try:
        try:
            stream = await _with_gemini_retry(_open_stream, max_attempts=3, base_delay=2.0)
        except Exception as first_err:
            log.error(f"[GEMINI MAIN STREAM] Giving up after retries: {first_err}")
            raise

        async for chunk in stream:
            if chunk.text:
                delta = chunk.text
                full_text += delta
                yield f"data: {json.dumps({'token': delta})}\n\n"

    except Exception as e:
        log.error(f"[CRITICAL RESPONSE STREAM EXCEPTION] {e}")
        yield f"data: {json.dumps({'error': str(e)})}\n\n"
        return

    session_lead.update(staged_lead_updates)

    meta = {
        "message": full_text,
        "lead_data": session_lead,
        "colleges_mentioned": colleges_in_context,
        "state_signature": state_tracker,
        "model_used": CHAT_MODEL,
    }
    yield f"data: {json.dumps({'done': True, 'meta': meta})}\n\n"