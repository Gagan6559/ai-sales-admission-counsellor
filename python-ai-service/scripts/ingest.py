import argparse
import json
import logging
import os
import sys
from pathlib import Path
from collections import defaultdict

import chromadb
from chromadb.utils import embedding_functions
from dotenv import load_dotenv, find_dotenv

# ══════════════════════════════════════════════════════════════
# CONFIG
# ══════════════════════════════════════════════════════════════

_SCRIPT_DIR   = Path(__file__).resolve().parent
_SERVICE_DIR  = _SCRIPT_DIR.parent
_PROJECT_ROOT = _SERVICE_DIR.parent

# ingest.py is normally run standalone (`python scripts/ingest.py`), not through
# the FastAPI app, so nothing else loads the .env file into the process
# environment for us — os.getenv() only sees real OS env vars unless we load
# it explicitly here. We check the service dir, project root, and then fall
# back to python-dotenv's own upward search so this works regardless of
# where the script is invoked from.
for _candidate in (_SERVICE_DIR / ".env", _PROJECT_ROOT / ".env"):
    if _candidate.is_file():
        load_dotenv(_candidate)
        break
else:
    load_dotenv(find_dotenv())

SHARED_DATA_PATH = os.getenv("SHARED_DATA_PATH", str(_PROJECT_ROOT / "shared-data"))
# NOTE: db/chroma_client.py (used by the running server) reads CHROMA_PERSIST_DIR.
# This used to read a different name (CHROMA_PATH), which meant ingestion and
# the live server could silently point at two different on-disk directories
# depending on each process's working directory. CHROMA_PERSIST_DIR is now the
# single source of truth; CHROMA_PATH is still honored as a legacy fallback.
CHROMA_PATH      = os.getenv("CHROMA_PERSIST_DIR") or os.getenv("CHROMA_PATH", str(_SERVICE_DIR / "chroma_db"))
COLLECTION_NAME  = os.getenv("COLLECTION_NAME",  "admission_kb")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════
# EMBEDDING FUNCTION — local sentence-transformers (free, unlimited, no
# network calls)
#
# We tried Gemini's hosted embed API here first, but its free tier caps
# embed_content at ~100 texts/minute TOTAL (counted per text inside a
# batch, not per API call) — with several thousand atomic chunks in this
# knowledge base, that made every `--reset` re-ingestion take ~an hour.
# Ingestion is something you'll re-run often while iterating on the data,
# so it belongs on a model with no rate limit. Gemini is still used for
# chat/classification in rag_service.py, where its free tier is much
# better suited (a handful of calls per conversation turn, not thousands
# of calls in one batch job).
#
# NOTE: this is a different vector space than the OpenAI or Gemini models
# this collection may have been built with previously (384-dim here vs.
# 1536/3072-dim for those) — you must re-run with --reset (the default)
# after switching.
#
# rag_service.py MUST embed queries with this exact same model name so
# indexed chunks and query vectors live in the same space — see
# LOCAL_EMBEDDING_MODEL in .env, read identically by both files.
# ══════════════════════════════════════════════════════════════

LOCAL_EMBEDDING_MODEL = os.getenv("LOCAL_EMBEDDING_MODEL", "all-MiniLM-L6-v2")

EMBEDDING_FN = embedding_functions.SentenceTransformerEmbeddingFunction(
    model_name=LOCAL_EMBEDDING_MODEL
)

log.info(f"[EMBEDDINGS] Using local sentence-transformers '{LOCAL_EMBEDDING_MODEL}' (no rate limit)")

# ══════════════════════════════════════════════════════════════
# SHORT-NAME → FULL-NAME LOOKUP
# Fixes a metadata mismatch: chunks created via _qa() store
# college=<short_name> (e.g. "nmims") instead of
# university_name=<full_name> (e.g. "NMIMS CDOE (Centre for
# Distance and Online Education)"). That made them invisible to
# retrieval's university_name $in [...] filters. This map lets us
# translate short_name -> full_name when building chunk metadata.
# ══════════════════════════════════════════════════════════════
def _load_short_to_full_name_map() -> dict:
    mapping = {}
    colleges_dir = Path(SHARED_DATA_PATH) / "colleges"
    if not colleges_dir.is_dir():
        return mapping
    for filepath in sorted(colleges_dir.glob("*.json")):
        try:
            with open(filepath, encoding="utf-8") as f:
                raw = json.load(f)
        except json.JSONDecodeError:
            continue
        short = raw.get("short_name", "")
        full  = raw.get("college", "")
        if short and full:
            mapping[short] = full
    return mapping

SHORT_TO_FULL_NAME = _load_short_to_full_name_map()

# ══════════════════════════════════════════════════════════════
# CHROMADB HELPERS
# ══════════════════════════════════════════════════════════════

def get_client():
    return chromadb.PersistentClient(path=CHROMA_PATH)

def get_collection(name: str):
    return get_client().get_or_create_collection(
        name=name,
        embedding_function=EMBEDDING_FN,
        metadata={"hnsw:space": "cosine"},
    )

def reset_collection(name: str):
    client = get_client()
    try:
        client.delete_collection(name)
        log.info(f"Dropped: {name}")
    except Exception:
        pass
    client.create_collection(
        name=name,
        embedding_function=EMBEDDING_FN,
        metadata={"hnsw:space": "cosine"},
    )
    log.info(f"Created fresh: {name}")

# ══════════════════════════════════════════════════════════════
# PRIMITIVE HELPERS
# ══════════════════════════════════════════════════════════════

def _j(items, sep=" | ") -> str:
    """Join a list or stringify a scalar."""
    if isinstance(items, list):
        return sep.join(str(x) for x in items if x)
    return str(items) if items else ""

def _c(text: str, topic: str, **meta) -> dict:
    """Build a chunk dict. Drops None/empty meta values."""
    c = {"text": text.strip(), "topic": topic}
    c.update({k: str(v) for k, v in meta.items() if v is not None and v != "" and v != []})
    return c

def _qa(question: str, answer: str, topic: str, **meta) -> list:
    """
    Return three variant chunks for a single Q&A pair.
    Variant 1: Structured Q/A (best for exact matches)
    Variant 2: Inline prose (best for semantic similarity)
    Variant 3: Question-only + answer (for incomplete queries)
    """
    if not (question.strip() and answer.strip()):
        return []
    return [
        _c(f"Q: {question}\nA: {answer}", topic, **meta),
        _c(f"{question} — {answer}", topic + "_inline", **meta),
        _c(f"Answer to '{question[:80]}': {answer}", topic + "_answer", **meta),
    ]

def _why_online(d: dict) -> list:
    for k in ("why_online_mba", "why_online_bba", "why_online_mca", "why_online"):
        v = d.get(k)
        if v:
            return v if isinstance(v, list) else [v]
    return []

# ══════════════════════════════════════════════════════════════
# SCHEMA-NORMALISATION HELPERS (backward + forward compat)
# ══════════════════════════════════════════════════════════════

def _normalise_eligibility(elig) -> tuple[str, str, str]:
    """
    Accept either:
      - old format: plain string  →  (string, "", string)
      - new format: {"indian_students": "...", "foreign_students": "..."}
                    →  (indian_text, foreign_text, combined_text)
    Returns (indian_str, foreign_str, combined_str)
    """
    if isinstance(elig, dict):
        indian  = elig.get("indian_students", "")
        foreign = elig.get("foreign_students", "")
        combined = "; ".join(filter(None, [indian, foreign]))
        return indian, foreign, combined
    # Plain string (old format)
    text = str(elig) if elig else ""
    return text, "", text

def _normalise_ideal_for(ideal) -> list:
    """
    Accept either:
      - old format: plain string  →  [string]
      - new format: list of strings  →  list as-is
    """
    if isinstance(ideal, list):
        return [x for x in ideal if x]
    return [str(ideal)] if ideal else []

def _normalise_contact(contact: dict) -> dict:
    """
    Accept either:
      - old format: {phone: "...", website: "...", email: "..."}
      - new format: {phone_toll_free: "...", phone_admissions: "...",
                     phone_student_support: "...", website: "...", email: "..."}
    Always returns a unified dict with all known phone keys present.
    """
    out = dict(contact)
    # If old-format single phone key, map it to toll_free for consistency
    if "phone" in out and "phone_toll_free" not in out:
        out["phone_toll_free"] = out.pop("phone")
    return out

def _recognition_flags(rec: dict) -> dict:
    """
    Merge old key (ugc_deb_approved) and new key (ugc_entitled_program)
    so validity chunk generation works for both formats.
    """
    merged = dict(rec)
    # Treat either key as the UGC approval flag
    ugc_val = merged.get("ugc_entitled_program") or merged.get("ugc_deb_approved") or ""
    merged["ugc_approved"] = ugc_val
    return merged

# ══════════════════════════════════════════════════════════════
# FLATTEN_COLLEGE 
# ══════════════════════════════════════════════════════════════

def flatten_college(data: dict) -> list:
    chunks = []
    college = data.get("college", "Unknown College")
    short   = data.get("short_name", college.lower().split()[0])
    desc    = data.get("description", "")
    loc     = data.get("location", "")
    typ     = data.get("type", "")

    def C(text, topic, **kw):
        return _c(text, topic, college=short, university_name=college, **kw)

    # ── 1. Overview (3 variants) ──────────────────────────────
    chunks.append(C(f"{college}: {desc}", "overview"))
    chunks.append(C(f"About {college}: Located in {loc}. Type: {typ}. {desc}", "overview_detailed"))
    chunks.append(C(f"What is {college}? {college} is {typ} located in {loc}.", "overview_qa"))

    # ── 2. Accreditation (atomic per item) ───────────────────
    accreds = data.get("accreditation", [])
    if accreds:
        chunks.append(C(f"{college} accreditations: {_j(accreds)}", "accreditation"))
        for acc in accreds:
            chunks.append(C(f"{college} is {acc} accredited.", "accreditation"))

    # ── 3. Recognition & Validity ────────────────────────────
    rec_raw = data.get("recognition_validity", {})
    if rec_raw:
        rec = _recognition_flags(rec_raw)
        chunks.append(C(
            f"{college} degree validity: UGC approved={rec.get('ugc_approved', '')}. "
            f"Valid for govt jobs={rec.get('valid_for_government_jobs', '')}. "
            f"Valid for UPSC={rec.get('valid_for_upsc_civil_services', rec.get('valid_for_upsc', ''))}. "
            f"WES recognised={rec.get('wes_recognised_canada_usa', rec.get('wes_recognised', ''))}. "
            f"NAAC grade={rec.get('naac_grade', '')}.",
            "validity"
        ))
        for k, v in rec.items():
            if v and k != "ugc_approved":
                chunks.append(C(
                    f"{college} — {k.replace('_', ' ')}: {v}. "
                    f"This means {college} online degree is valid for {k.replace('_', ' ')}.",
                    "validity"
                ))
        chunks += _qa(
            f"Is {college} online degree valid for government jobs?",
            f"Yes. {college} is UGC approved. Its online degree is fully valid for government jobs, "
            f"PSUs, UPSC, and state public service commissions. The certificate does not say 'online'.",
            "validity_qa", college=short
        )
        chunks += _qa(
            f"Is {college} online degree equivalent to a regular degree?",
            f"Yes. {college} is {_j(accreds)} accredited. UGC-approved online degrees are equivalent "
            f"to regular degrees by law. Employers and government bodies treat them equally.",
            "validity_qa", college=short
        )

    # ── 4. Online Courses — Masters & Bachelors ───────────────
    LEVEL_LABELS = {
        "masters":             "Master's",
        "bachelors":           "Bachelor's",
        "integrated_programs": "Integrated",
    }
    for level, degree_type in LEVEL_LABELS.items():
        for course in data.get("online_courses", {}).get(level, []):
            c_name  = course.get("name", "")
            fee_t   = course.get("fee_total", "")
            fee_ann = course.get("fee_annual", "")
            fee_s   = course.get("fee_per_sem", "")
            emi     = course.get("emi_options", course.get("emi_per_month", ""))
            dur     = course.get("duration", "")
            emi_av  = course.get("emi_available", False)
            specs   = course.get("specialisations", [])
            dual    = course.get("dual_specialisations", [])
            highs   = course.get("highlights", [])
            careers = course.get("careers", [])
            curr    = course.get("curriculum", {})

            elig_in, elig_fo, elig_combined = _normalise_eligibility(
                course.get("eligibility", "")
            )
            ideal_list = _normalise_ideal_for(course.get("ideal_for", ""))
            ideal_str  = _j(ideal_list, ". ")

            # 4a. Full course summary
            chunks.append(C(
                f"{college} {c_name} Online: "
                f"Total fee {fee_t}. Per semester {fee_s}. "
                f"Duration {dur}. "
                f"Eligibility (Indian students): {elig_in}. "
                f"Best for: {ideal_str}. No entrance exam required.",
                "course_summary",
                course_name=c_name, degree_type=degree_type,
                scholarship_available="yes"
            ))

            # 4b. Fee chunk
            fee_annual_part = f" Annual fee {fee_ann}." if fee_ann else ""
            chunks.append(C(
                f"{college} {c_name} fee: Total {fee_t}.{fee_annual_part} "
                f"Per semester {fee_s}. EMI starts from {emi}.",
                "course_fee",
                course_name=c_name, degree_type=degree_type, fees=fee_t
            ))

            # 4c. EMI-specific chunk
            if emi or emi_av:
                chunks.append(C(
                    f"{college} {c_name} EMI option: {emi}. "
                    f"You can pay in easy monthly installments. "
                    f"Total fee {fee_t} over {dur}.",
                    "course_emi",
                    course_name=c_name, fees=fee_t
                ))

            # 4d. Eligibility chunks
            chunks.append(C(
                f"{college} {c_name} eligibility for Indian students: {elig_in}. "
                f"No entrance exam needed for online mode. Direct admission.",
                "course_eligibility",
                course_name=c_name, degree_type=degree_type
            ))
            if elig_fo:
                chunks.append(C(
                    f"{college} {c_name} eligibility for foreign/international students: {elig_fo}.",
                    "course_eligibility",
                    course_name=c_name, degree_type=degree_type
                ))

            # 4e. Duration chunk
            chunks.append(C(
                f"{college} {c_name} duration: {dur}. "
                f"Online mode — weekend classes only. "
                f"All lectures recorded for flexible study.",
                "course_duration",
                course_name=c_name
            ))

            # 4f. Ideal for / target audience
            for item in ideal_list:
                chunks.append(C(
                    f"Who should do {college} {c_name}: {item}",
                    "target_profile", course_name=c_name
                ))
            if ideal_list:
                chunks.append(C(
                    f"{college} {c_name} is best for: {ideal_str}",
                    "target_profile", course_name=c_name
                ))

            # 4g. Careers
            if careers:
                chunks.append(C(
                    f"{college} {c_name} career options after completion: {_j(careers)}.",
                    "career_outcomes", course_name=c_name
                ))
                for role in careers:
                    chunks.append(C(
                        f"Career after {college} {c_name}: {role}.",
                        "career_outcomes", course_name=c_name
                    ))
                chunks += _qa(
                    f"What jobs can I get after {c_name} from {college}?",
                    f"After completing {c_name} from {college} you can work as: {_j(careers)}.",
                    "career_qa", college=short, course_name=c_name
                )

            # 4h. Curriculum
            if curr:
                all_subjects = []
                for sem_key in sorted(curr.keys()):
                    subjects = curr[sem_key]
                    sem_label = sem_key.replace("_", " ").title()
                    all_subjects.extend(subjects)
                    chunks.append(C(
                        f"{college} {c_name} {sem_label} subjects: {_j(subjects)}.",
                        "course_curriculum", course_name=c_name
                    ))
                chunks.append(C(
                    f"{college} {c_name} full curriculum covers: {_j(all_subjects)}.",
                    "course_curriculum", course_name=c_name
                ))
                chunks += _qa(
                    f"What subjects are taught in {college} {c_name}?",
                    f"{college} {c_name} covers: {_j(all_subjects)}.",
                    "curriculum_qa", college=short, course_name=c_name
                )

            # 4i. Dual specialisations
            if dual:
                chunks.append(C(
                    f"{college} {c_name} dual specialisation options: {_j(dual)}. "
                    f"Students can choose two specialisations simultaneously.",
                    "course_specialisations_list", course_name=c_name
                ))
                for ds in dual:
                    chunks.append(C(
                        f"{college} {c_name} offers dual specialisation in {ds}.",
                        "course_specialisation", course_name=c_name, specialization=ds
                    ))
                chunks += _qa(
                    f"Does {college} {c_name} offer dual specialisation?",
                    f"Yes. {college} {c_name} offers dual specialisation in: {_j(dual)}.",
                    "course_specialisation_qa", college=short, course_name=c_name
                )

            # 4i-ext. Dual specialisation FEES
            ds_fee_t   = course.get("dual_specialisations_fees", "")
            ds_fee_otp = course.get("dual_specialisations_fees_one_time_payment", "")
            ds_fee_sem = course.get("dual_specialisations_fees_per_semester", "")
            ds_fee_emi = course.get("dual_specialisations_fees_emi_option", "")
            fee_otp    = course.get("fee_one_time_payment", "")

            if fee_otp:
                chunks.append(C(
                    f"{college} {c_name} one-time payment option: {fee_otp} "
                    f"(discounted vs total {fee_t}). Pay full fee upfront and save.",
                    "course_fee",
                    course_name=c_name, degree_type=degree_type, fees=fee_t
                ))
                chunks += _qa(
                    f"Is there a discount for one-time payment for {c_name} at {college}?",
                    f"Yes. {college} {c_name} can be paid in full at {fee_otp} "
                    f"(one-time) vs {fee_t} if paid per semester. EMI option is also available at {emi}.",
                    "course_fee_qa", college=short, course_name=c_name, fees=fee_t
                )

            if ds_fee_t:
                chunks.append(C(
                    f"{college} {c_name} dual specialisation fee: Total {ds_fee_t}. "
                    f"Per semester {ds_fee_sem}. "
                    f"One-time payment {ds_fee_otp}. EMI {ds_fee_emi}.",
                    "course_fee",
                    course_name=c_name, degree_type=degree_type, fees=ds_fee_t
                ))
                chunks.append(C(
                    f"{college} {c_name} dual specialisation EMI option: {ds_fee_emi}. "
                    f"Total dual spec fee {ds_fee_t} over {dur}.",
                    "course_emi",
                    course_name=c_name, fees=ds_fee_t
                ))
                chunks += _qa(
                    f"What is the fee for dual specialisation in {c_name} at {college}?",
                    f"The dual specialisation fee for {college} {c_name} is {ds_fee_t} total. "
                    f"Per semester: {ds_fee_sem}. One-time payment: {ds_fee_otp}. "
                    f"EMI available at {ds_fee_emi}.",
                    "course_fee_qa", college=short, course_name=c_name, fees=ds_fee_t
                )

            # 4i-ext2. Per-specialisation wise fees
            spec_wise_fees = course.get("specialisation_wise_fees", {})
            if isinstance(spec_wise_fees, dict) and spec_wise_fees:
                fee_groups = defaultdict(list)

                for sp, sp_fee in spec_wise_fees.items():

                    # ── Dict format: e.g. MA, where each spec has its own fee breakdown ──
                    if isinstance(sp_fee, dict):
                        ft     = sp_fee.get("fee_total", "")
                        fs     = sp_fee.get("fee_per_sem", "")
                        fotp   = sp_fee.get("fee_one_time_payment", "")
                        sp_dur = sp_fee.get("duration", dur)
                        if not ft:
                            continue
                        chunks.append(C(
                            f"{college} offers {c_name} with {sp} specialisation. "
                            f"Fee: {ft}. Per semester: {fs}. One-time payment: {fotp}. "
                            f"Duration: {sp_dur}. No entrance exam.",
                            "course_specialisation",
                            course_name=c_name, specialization=sp,
                            degree_type=degree_type, fees=ft
                        ))
                        chunks.append(C(
                            f"{college} {c_name} {sp} fee: {ft} total. "
                            f"Per semester {fs}. One-time payment {fotp}.",
                            "course_fee",
                            course_name=c_name, specialization=sp,
                            degree_type=degree_type, fees=ft
                        ))
                        chunks += _qa(
                            f"What is the fee for {c_name} {sp} at {college}?",
                            f"The fee for {college} {c_name} with {sp} specialisation is {ft} total. "
                            f"Per semester: {fs}. One-time payment: {fotp}. EMI available at {emi}.",
                            "course_fee_qa", college=short, course_name=c_name,
                            specialization=sp, fees=ft
                        )
                        continue

                    # ── String format: e.g. MBA, "Business Analytics": "₹2,25,000" ──
                    if not isinstance(sp_fee, str):
                        continue

                    fee_groups[sp_fee].append(sp)

                    chunks.append(C(
                        f"{college} offers {c_name} with {sp} specialisation. "
                        f"Fee: {sp_fee} total. Duration: {dur}. No entrance exam.",
                        "course_specialisation",
                        course_name=c_name, specialization=sp,
                        degree_type=degree_type, fees=sp_fee
                    ))
                    chunks.append(C(
                        f"{college} {c_name} {sp} fee: {sp_fee} total. "
                        f"Duration: {dur}. No entrance exam.",
                        "course_fee",
                        course_name=c_name, specialization=sp,
                        degree_type=degree_type, fees=sp_fee
                    ))
                    chunks += _qa(
                        f"What is the fee for {c_name} {sp} at {college}?",
                        f"The fee for {college} {c_name} with {sp} specialisation is {sp_fee} total. "
                        f"No entrance exam required.",
                        "course_fee_qa", college=short, course_name=c_name,
                        specialization=sp, fees=sp_fee
                    )

                # Grouped chunk — still useful for "which specialisations cost ₹X" type queries
                for sp_fee, sp_list in fee_groups.items():
                    chunks.append(C(
                        f"{college} {c_name} specialisations priced at {sp_fee}: {_j(sp_list)}.",
                        "course_fee",
                        course_name=c_name, degree_type=degree_type, fees=sp_fee
                    ))

            # 4i-ext3. Per-dual-specialisation wise fees
            dual_wise_fees = course.get("dual_specialisations_wise_fees", {})
            if isinstance(dual_wise_fees, dict) and dual_wise_fees:
                for ds, ds_fee in dual_wise_fees.items():
                    if not isinstance(ds_fee, str):
                        continue
                    chunks.append(C(
                        f"{college} {c_name} dual specialisation with {ds}: fee {ds_fee}. "
                        f"Students get two specialisations simultaneously.",
                        "course_specialisation",
                        course_name=c_name, specialization=ds,
                        degree_type=degree_type, fees=ds_fee
                    ))
                    chunks += _qa(
                        f"What is the fee for {c_name} dual specialisation with {ds} at {college}?",
                        f"The dual specialisation fee for {college} {c_name} with {ds} is {ds_fee}. "
                        f"EMI available at {ds_fee_emi}.",
                        "course_fee_qa", college=short, course_name=c_name, fees=ds_fee
                    )

            # 4k. Consolidated specialisations chunk
            if specs:
                chunks.append(C(
                    f"{college} {c_name} specialisations available: {_j(specs)}. "
                    f"Total fee: {fee_t}. No entrance exam.",
                    "course_specialisations_list",
                    course_name=c_name, fees=fee_t
                ))

            # 4l. Per-highlight atomic chunks
            for high in highs:
                chunks.append(C(
                    f"{college} {c_name} advantage: {high}",
                    "course_highlight", course_name=c_name
                ))

            # 4m. Q&A variants for this course
            chunks += _qa(
                f"What is the fee for {c_name} at {college}?",
                f"The total fee for {c_name} at {college} is {fee_t}"
                f"{', annual fee ' + fee_ann if fee_ann else ''}"
                f", payable as {fee_s} per semester. EMI option: {emi}.",
                "course_fee_qa", college=short, course_name=c_name, fees=fee_t
            )
            chunks += _qa(
                f"Am I eligible for {college} {c_name}?",
                f"Eligibility for {college} {c_name}: {elig_combined}. "
                f"No entrance exam is required. Apply directly.",
                "course_eligibility_qa", college=short, course_name=c_name
            )
            chunks += _qa(
                f"What specialisations does {college} offer in {c_name}?",
                f"{college} {c_name} offers these specialisations: {_j(specs)}.",
                "course_specialisation_qa", college=short, course_name=c_name
            )

            # 4n. Collaborated Programs
            collab_programs = course.get("collaborated_programs", [])
            if collab_programs:
                chunks.append(C(
                    f"{college} {c_name} collaboration programs: {_j(collab_programs)}. "
                    f"These are industry-partnered specialisations with added credentials.",
                    "course_highlight",
                    course_name=c_name
                ))
                for cp in collab_programs:
                    chunks.append(C(
                        f"{college} {c_name} offers {cp} — an industry collaboration program.",
                        "course_highlight",
                        course_name=c_name
                    ))
                chunks += _qa(
                    f"Does {college} {c_name} have any collaboration or industry partnership programs?",
                    f"Yes. {college} {c_name} offers the following collaborated programs: {_j(collab_programs)}.",
                    "course_highlight_qa", college=short, course_name=c_name
                )

            # 4o. Regional medium specialisations
            regional = course.get("regional_medium_specialisations", {})
            if regional and isinstance(regional, dict):
                note  = regional.get("note", "")
                langs = {k: v for k, v in regional.items() if k != "note"}
                if note:
                    chunks.append(C(
                        f"{college} {c_name} regional medium option: {note}",
                        "course_highlight", course_name=c_name
                    ))
                for medium, fee in langs.items():
                    chunks.append(C(
                        f"{college} {c_name} available in {medium}. Fee: {fee}. "
                        f"Duration: {dur}. No entrance exam.",
                        "course_specialisation",
                        course_name=c_name, specialization=medium,
                        degree_type=degree_type, fees=fee
                    ))
                if langs:
                    chunks.append(C(
                        f"{college} {c_name} regional medium fees: "
                        f"{_j([f'{m}: {f}' for m, f in langs.items()])}.",
                        "course_fee", course_name=c_name
                    ))
                    chunks += _qa(
                        f"Is {college} {c_name} available in regional languages?",
                        f"Yes. {college} {c_name} is available in: "
                        f"{_j(list(langs.keys()))}. Fees start from ₹90,000.",
                        "course_highlight_qa", college=short, course_name=c_name
                    )

    # ── 5. Offline brief (comparison context) ─────────────────
    offline = data.get("offline_courses_brief", {})
    if offline:
        note  = offline.get("note", "")
        items = {k: v for k, v in offline.items() if k not in ("note", "key_difference")}
        if note:
            chunks.append(C(f"{college} offline vs online: {note}", "offline_comparison"))
        for prog, detail in items.items():
            chunks.append(C(
                f"{college} offline {prog} (for comparison only): {detail}. "
                f"Online is significantly cheaper and requires no entrance exam.",
                "offline_comparison"
            ))

    # ── 6. Online vs Offline advantages (atomic) ──────────────
    ovo = data.get("online_vs_offline_comparison", data.get("online_vs_offline", {}))
    advantages = ovo.get("online_clear_advantages", []) if isinstance(ovo, dict) else []
    if advantages:
        chunks.append(C(
            f"Why choose {college} online over offline: {_j(advantages)}",
            "online_advantage"
        ))
        for adv in advantages:
            chunks.append(C(f"{college} online benefit: {adv}", "online_advantage"))
    when_offline = (ovo.get("when_offline_might_suit", "") or
                    ovo.get("recommendation", "")) if isinstance(ovo, dict) else ""
    if when_offline:
        chunks.append(C(when_offline, "recommendation"))

    # ── 7. Placement support (atomic) ─────────────────────────
    ps = data.get("placement_support", {})
    if ps:
        avg         = ps.get("avg_salary_after_online_mba", ps.get("avg_package_online", ""))
        serv        = ps.get("online_placement", ps.get("online_placement_services", ""))
        initiatives = ps.get("job_readiness_initiatives", [])

        if avg:
            chunks.append(C(
                f"{college} average salary after online MBA: {avg}.",
                "placement", placement_available="yes"
            ))
        if serv:
            chunks.append(C(
                f"{college} placement services: {serv}",
                "placement", placement_available="yes"
            ))
        if initiatives:
            chunks.append(C(
                f"{college} job readiness initiatives: {_j(initiatives)}.",
                "placement", placement_available="yes"
            ))
            for init in initiatives:
                chunks.append(C(
                    f"{college} offers '{init}' as part of its job readiness programme.",
                    "placement", placement_available="yes"
                ))

        recruiters = ps.get("top_recruiters", [])
        if recruiters:
            chunks.append(C(
                f"{college} top recruiters: {_j(recruiters)}",
                "placement", placement_available="yes"
            ))
            for company in recruiters:
                chunks.append(C(
                    f"{company} recruits from {college}.",
                    "recruiter", placement_available="yes"
                ))

    # ── 8. Scholarships (atomic) ──────────────────────────────
    scholarships = data.get("scholarships", data.get("scholarships_online", []))
    if scholarships:
        chunks.append(C(
            f"{college} scholarships: {_j(scholarships)}",
            "scholarship", scholarship_available="yes"
        ))
        for s in scholarships:
            chunks.append(C(
                f"{college} scholarship: {s}",
                "scholarship", scholarship_available="yes"
            ))
        chunks += _qa(
            f"What scholarships are available at {college}?",
            f"{college} offers: {_j(scholarships)}",
            "scholarship_qa", college=short, scholarship_available="yes"
        )

    # ── 9. EMI and Loan (atomic) ──────────────────────────────
    emi_data = data.get("emi_and_loan", data.get("emi_options", {}))
    if emi_data and isinstance(emi_data, dict):
        monthly   = emi_data.get("monthly_range", "")
        zero      = emi_data.get("zero_interest", "")
        providers = _j(emi_data.get("loan_partners", emi_data.get("providers", [])))
        no_col    = emi_data.get("no_collateral", emi_data.get("no_collateral_limit", ""))
        if monthly:
            chunks.append(C(
                f"{college} EMI: {monthly} per month. Zero interest: {zero}. "
                f"Loan without collateral: {no_col}.",
                "emi_loan"
            ))
        for provider in emi_data.get("loan_partners", emi_data.get("providers", [])):
            chunks.append(C(
                f"{college} education loan available from: {provider}. No collateral required.",
                "emi_loan"
            ))
        chunks += _qa(
            f"Is EMI available for {college}?",
            f"Yes. {college} offers EMI starting from {monthly} per month. "
            f"Zero interest option available. Loans through {providers}.",
            "emi_qa", college=short
        )

    # ── 10. Admission Process (per step + consolidated) ───────
    process = data.get("admission_process_online", data.get("admission_process", []))
    if process:
        steps = process if isinstance(process, list) else [str(process)]
        chunks.append(C(
            f"{college} online admission process: {_j(steps, ' → ')}",
            "admission_process"
        ))
        for i, step in enumerate(steps, 1):
            chunks.append(C(f"{college} admission step {i}: {step}", "admission_step"))
        chunks += _qa(
            f"How do I apply to {college} online?",
            f"Application process: {_j(steps, ' → ')}",
            "admission_qa", college=short
        )

    # ── 11. Learning Experience (every field = chunk) ─────────
    le = data.get("learning_experience", {})
    if le:
        for k, v in le.items():
            if v:
                chunks.append(C(
                    f"{college} {k.replace('_', ' ')}: {v}",
                    "learning_experience"
                ))
        chunks.append(C(
            f"{college} learning model: {' | '.join(f'{k}: {v}' for k, v in le.items() if v)}",
            "learning_experience"
        ))
        chunks += _qa(
            f"How do online classes work at {college}?",
            f"Platform: {le.get('platform', '')}. "
            f"Schedule: {le.get('class_schedule', '')}. "
            f"Exams: {le.get('exams', '')}. "
            f"AI Tutor: {le.get('ai_tutor', 'Not specified')}.",
            "learning_qa", college=short
        )

    # ── 12. Target Profiles (atomic) ──────────────────────────
    profiles = data.get("target_profiles", data.get("target_student_profiles", []))
    for profile in profiles:
        chunks.append(C(f"{college} is ideal for: {profile}", "target_profile"))
    if profiles:
        chunks.append(C(
            f"Who should enroll at {college}: {_j(profiles)}",
            "target_profile"
        ))

    # ── 13. Documents required ────────────────────────────────
    docs = data.get("documents_required", [])
    if docs:
        chunks.append(C(
            f"{college} documents required for admission: {_j(docs)}",
            "admission_docs"
        ))

    # ── 14. Contact information ───────────────────────────────
    #  Handles both old {phone} and new {phone_toll_free, phone_admissions,
    #  phone_student_support} formats.
    contact_raw = data.get("contact", {})
    if contact_raw:
        contact = _normalise_contact(contact_raw)
        phone_parts = []
        if contact.get("phone_toll_free"):
            phone_parts.append(f"Toll-free: {contact['phone_toll_free']}")
        if contact.get("phone_admissions"):
            phone_parts.append(f"Admissions: {contact['phone_admissions']}")
        if contact.get("phone_student_support"):
            phone_parts.append(f"Student support: {contact['phone_student_support']}")
        phone_str = " | ".join(phone_parts) if phone_parts else ""
        chunks.append(C(
            f"{college} contact: Website: {contact.get('website', '')}. "
            f"Phone — {phone_str}. "
            f"Email: {contact.get('email', '')}.",
            "contact"
        ))
        # Atomic phone chunks so each number is individually retrievable
        for label, key in [
            ("toll-free", "phone_toll_free"),
            ("admissions", "phone_admissions"),
            ("student support", "phone_student_support"),
        ]:
            if contact.get(key):
                chunks.append(C(
                    f"{college} {label} phone number: {contact[key]}.",
                    "contact"
                ))

    # ── 15. College-specific FAQs ─────────────────────────────
    for faq in data.get("faqs_college_specific", []):
        q = faq.get("q", "")
        a = faq.get("a", "")
        if q and a:
            chunks += _qa(q, a, "college_faq", college=short)

    # ── 16. USPs and unique advantages ───────────────────────
    usps = data.get("unique_selling_points", [])
    for usp in usps:
        chunks.append(C(f"{college} unique advantage: {usp}", "college_usp"))
    if usps:
        chunks.append(C(f"Why choose {college}: {_j(usps)}", "college_usp"))

    # ── 17. Campuses ──────────────────────────────────────────
    campuses = data.get("campuses", [])
    if campuses:
        chunks.append(C(
            f"{college} campuses: {_j(campuses)}. Online students do not need to visit any campus.",
            "campus_info"
        ))

    # ── 18. Hostel info ───────────────────────────────────────
    hostel = data.get("hostel", "")
    if hostel:
        chunks.append(C(
            f"{college} hostel: {hostel}. Online students do not need hostel.",
            "hostel_info"
        ))

    return chunks


# ══════════════════════════════════════════════════════════════
# FLATTEN_COURSE   (~30 chunks per course JSON)
# ══════════════════════════════════════════════════════════════

def flatten_course(data: dict) -> list:
    chunks = []
    course = data.get("course", "Unknown Course")

    why_list    = _why_online(data)
    offline_cmp = data.get("offline_comparison_brief", "")
    dur         = data.get("duration", "")
    ideal_list  = _normalise_ideal_for(data.get("ideal_for", ""))
    ideal_str   = _j(ideal_list, ". ")

    # ── 1. Course overview ────────────────────────────────────
    chunks.append(_c(
        f"{course} Online: {ideal_str}. Duration: {dur}. "
        f"No entrance exam. Weekend classes. Same degree as campus.",
        "course_overview", course_name=course
    ))

    # ── 2. Why online (atomic) ────────────────────────────────
    for reason in why_list:
        chunks.append(_c(f"Why {course} online: {reason}", "online_advantage", course_name=course))
    if why_list:
        chunks.append(_c(
            f"Benefits of online {course}: {_j(why_list)}",
            "online_advantage", course_name=course
        ))

    # ── 3. Offline comparison ─────────────────────────────────
    if offline_cmp:
        chunks.append(_c(
            f"Online vs offline {course}: {offline_cmp}",
            "offline_comparison", course_name=course
        ))
        chunks += _qa(
            f"Is online {course} better than offline?",
            offline_cmp,
            "offline_comparison_qa", course_name=course
        )

    # ── 4. Eligibility (handles string & dict) ────────────────
    elig_raw = data.get("eligibility", {})
    if isinstance(elig_raw, dict):
        gen   = elig_raw.get("general", "")
        exams = _j(elig_raw.get("entrance_exams", []))
        wexp  = elig_raw.get("work_experience", "")
        if gen:
            chunks.append(_c(
                f"{course} eligibility: {gen}. No entrance exam needed for online. "
                f"Accepted entrance exams (offline reference only): {exams}.",
                "course_eligibility", course_name=course
            ))
            chunks += _qa(
                f"What is the eligibility for online {course}?",
                f"{gen}. No entrance exam required for online admission.",
                "eligibility_qa", course_name=course
            )
        if wexp:
            chunks.append(_c(
                f"{course} work experience requirement: {wexp}",
                "course_eligibility", course_name=course
            ))
    elif elig_raw:
        chunks.append(_c(
            f"{course} eligibility: {elig_raw}. No entrance exam needed for online.",
            "course_eligibility", course_name=course
        ))

    # ── 5. Per-college options (fully atomic) ──────────────────
    for opt in data.get("college_options", []):
        cn      = opt.get("college", "")
        fee     = opt.get("fee_total", "")
        fee_ann = opt.get("fee_annual", "")
        emi     = opt.get("emi_per_month", "")
        usp     = opt.get("usp", "")
        ideal_c = opt.get("ideal_candidate", "")
        specs   = opt.get("best_specialisations", [])
        place   = opt.get("placement_avg", "")
        schol   = opt.get("scholarship_special", "")

        fee_ann_part = f" Annual: {fee_ann}." if fee_ann else ""
        chunks.append(_c(
            f"{course} at {cn}: Fee {fee}.{fee_ann_part} EMI {emi}/month. "
            f"Best for: {ideal_c}. USP: {usp}. "
            f"Specialisations: {_j(specs)}. Avg placement: {place}.",
            "college_course_fee",
            course_name=course, university_name=cn, fees=fee,
            scholarship_available="yes" if schol else "no",
            placement_available="yes" if place else "no"
        ))
        chunks.append(_c(
            f"{cn} {course} fee: {fee} total. EMI: {emi} per month. No entrance exam.",
            "course_fee", course_name=course, university_name=cn, fees=fee
        ))
        if usp:
            chunks.append(_c(
                f"Why {cn} for {course}: {usp}",
                "college_usp", course_name=course, university_name=cn
            ))
        if place:
            chunks.append(_c(
                f"{cn} {course} average salary after completion: {place}.",
                "placement", course_name=course, university_name=cn, placement_available="yes"
            ))
        if schol:
            chunks.append(_c(
                f"{cn} {course} scholarship: {schol}",
                "scholarship", course_name=course, university_name=cn, scholarship_available="yes"
            ))
        for spec in specs:
            chunks.append(_c(
                f"{cn} {course} — {spec} specialisation. Fee: {fee}. EMI: {emi}/month. "
                f"Ideal for: {ideal_c}.",
                "course_specialisation",
                course_name=course, university_name=cn,
                specialization=spec, fees=fee
            ))
        chunks += _qa(
            f"What is the fee for {course} at {cn}?",
            f"{cn} {course} fee is {fee} total, payable as {emi} per month EMI.",
            "course_fee_qa", course_name=course, university_name=cn, fees=fee
        )
        chunks += _qa(
            f"Which specialisation is best at {cn} for {course}?",
            f"{cn} offers {_j(specs)} for {course}. USP: {usp}.",
            "specialisation_qa", course_name=course, university_name=cn
        )

    # ── 6. Specialisations list ───────────────────────────────
    specs_list = data.get("specialisations", [])
    if specs_list:
        chunks.append(_c(
            f"{course} specialisations across all colleges: {_j(specs_list)}",
            "course_specialisations_list", course_name=course
        ))
        for spec in specs_list:
            chunks.append(_c(
                f"{course} {spec} specialisation is available online.",
                "course_specialisation", course_name=course, specialization=spec
            ))

    # ── 7. Salary and career ───────────────────────────────────
    salary = data.get("average_salary", {})
    for level, val in salary.items():
        chunks.append(_c(
            f"Average salary for {course} ({level.replace('_', ' ')}): {val}",
            "salary_data", course_name=course
        ))
    if salary:
        chunks += _qa(
            f"What salary can I expect after completing {course}?",
            f"Salary after {course}: Fresher: {salary.get('fresher', '')}. "
            f"3 years exp: {salary.get('3_years_exp', '')}. "
            f"5+ years: {salary.get('5_plus_years', '')}.",
            "salary_qa", course_name=course
        )

    careers = data.get("career_prospects", data.get("career_outcomes", []))
    if careers:
        chunks.append(_c(
            f"{course} career options: {_j(careers)}",
            "career_outcomes", course_name=course
        ))
        for role in careers:
            chunks.append(_c(f"{course} career: {role}", "career_outcomes", course_name=course))

    # ── 8. Fee range ──────────────────────────────────────────
    fee_range = data.get("fee_range", "")
    most_aff  = data.get("most_affordable", "")
    most_pres = data.get("most_prestigious", "")
    if fee_range:
        chunks.append(_c(
            f"{course} fee range across all colleges: {fee_range}. "
            f"Most affordable: {most_aff}. Most prestigious: {most_pres}.",
            "course_fee", course_name=course
        ))

    # ── 9. Recommendation guide ───────────────────────────────
    rec_guide = data.get("course_recommendation_guide", {})
    for profile, detail in rec_guide.items():
        if isinstance(detail, dict):
            for sub_profile, advice in detail.items():
                chunks.append(_c(
                    f"Recommendation for {profile}/{sub_profile}: {advice}",
                    "recommendation_guide", course_name=course
                ))
        elif detail:
            chunks.append(_c(
                f"Recommendation for {profile}: {detail}",
                "recommendation_guide", course_name=course
            ))

    # ── 10. Old-format college_comparison key ─────────────────
    college_cmp = data.get("college_comparison", {})
    for clg, details in college_cmp.items():
        if isinstance(details, dict):
            fee_py   = details.get("fee_per_year", "")
            intake   = details.get("intake", "")
            strengths = details.get("strengths", "")
            avg_pkg  = details.get("avg_package", "")
            chunks.append(_c(
                f"{course} at {clg.upper()}: "
                f"Fee {fee_py}/year. Intake: {intake}. "
                f"Strengths: {strengths}. Avg package: {avg_pkg}.",
                "college_comparison",
                course_name=course, university_name=clg.upper()
            ))
            chunks += _qa(
                f"What is {course} fee at {clg.upper()}?",
                f"{clg.upper()} {course} fee is {fee_py} per year. Strengths: {strengths}.",
                "course_fee_qa", course_name=course, university_name=clg.upper()
            )

    return chunks


# ══════════════════════════════════════════════════════════════
# FLATTEN_FAQS   (~40 chunks per FAQ JSON)
# ══════════════════════════════════════════════════════════════

def flatten_faqs(data: dict) -> list:
    chunks = []

    def _extract_items(obj) -> list:
        items = []
        if isinstance(obj, list):
            for x in obj:
                if isinstance(x, dict) and ("question" in x or "q" in x):
                    items.append(x)
                elif isinstance(x, dict):
                    items.extend(_extract_items(x))
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("faqs",):
                    items.extend(_extract_items(v))
                elif isinstance(v, list):
                    items.extend(_extract_items(v))
                elif isinstance(v, dict) and ("question" in v or "q" in v):
                    items.append(v)
        return items

    faq_list  = data.get("faqs", data) if isinstance(data, dict) else data
    all_items = _extract_items(faq_list)

    for item in all_items:
        q   = (item.get("question") or item.get("q") or "").strip()
        a   = (item.get("answer") or item.get("a") or item.get("response") or "").strip()
        cat = item.get("category", "general")
        if not (q and a):
            continue

        chunks += _qa(q, a, f"faq_{cat}")

        for point in item.get("proof_points", item.get("key_points", item.get("key_facts", []))):
            chunks.append(_c(f"Fact supporting '{q[:60]}': {point}", "faq_proof"))

        for step in item.get("handling_steps", []):
            chunks.append(_c(f"Step to handle '{q[:60]}': {step}", "objection_handling"))

    contact_block = data.get("contact_us", {})
    if contact_block.get("message"):
        chunks.append(_c(contact_block["message"], "lead_capture"))
    for svc in contact_block.get("services", []):
        chunks.append(_c(f"Free service offered: {svc}", "services"))

    return chunks


# ══════════════════════════════════════════════════════════════
# FLATTEN_SALES   (~60-80 chunks per sales JSON)
# Handles: objections, success_stories, course_comparison,
#          roi_and_outcomes, urgency_triggers
# ══════════════════════════════════════════════════════════════

def flatten_sales(data: dict) -> list:
    chunks = []

    COURSE_BLOCK_SKIP = {
        "category", "description", "title",
        "objections", "urgency_triggers", "closing_scripts",
        "student_profiles_and_outcomes", "statistics_and_proof_points",
        "university_specific_social_proof", "fear_removal_statements",
        "course_recommendation_guide", "batch_calendars",
        "scholarship_deadlines", "cost_of_delay_arguments",
        "why_now_objection_handling", "seasonal_urgency_patterns",
        "seat_scarcity_by_program", "counsellor_slot_urgency",
        "online_vs_offline_financial_proof", "government_job_financial_upgrade",
        "emi_affordability_proof", "scholarship_financial_impact",
        "mba_roi", "bba_roi", "mca_roi",
    }

    # ── A. Course comparison blocks ───────────────────────────
    for key, val in data.items():
        if key in COURSE_BLOCK_SKIP or not isinstance(val, dict):
            continue
        course_name = val.get("course", key.upper())
        why_online  = _why_online(val)
        offline_cmp = val.get("offline_comparison_brief", "")
        ideal_list  = _normalise_ideal_for(val.get("ideal_for", ""))
        ideal_str   = _j(ideal_list, ". ")
        dur         = val.get("duration", "")

        if ideal_str or why_online:
            chunks.append(_c(
                f"{course_name}: {ideal_str}. Duration: {dur}.",
                "course_overview", course_name=course_name
            ))
        for reason in why_online:
            chunks.append(_c(
                f"Why {course_name} online: {reason}",
                "online_advantage", course_name=course_name
            ))
        if offline_cmp:
            chunks.append(_c(
                f"Online vs offline {course_name}: {offline_cmp}",
                "offline_comparison", course_name=course_name
            ))

        for opt in val.get("college_options", []):
            cn      = opt.get("college", "")
            fee     = opt.get("fee_total", "")
            fee_ann = opt.get("fee_annual", "")
            emi     = opt.get("emi_per_month", "")
            usp     = opt.get("usp", "")
            ideal_c = opt.get("ideal_candidate", "")
            specs   = opt.get("best_specialisations", [])
            place   = opt.get("placement_avg", "")
            schol   = opt.get("scholarship_special", "")

            fee_ann_part = f" Annual: {fee_ann}." if fee_ann else ""
            chunks.append(_c(
                f"{course_name} at {cn}: Fee {fee}.{fee_ann_part} EMI {emi}/month. "
                f"USP: {usp}. Best for: {ideal_c}. "
                f"Specialisations: {_j(specs)}. Avg placement: {place}.",
                "college_course_fee",
                course_name=course_name, university_name=cn, fees=fee,
                placement_available="yes" if place else "no"
            ))
            chunks.append(_c(
                f"{cn} {course_name} fee: {fee} total. EMI {emi}/month.",
                "course_fee", course_name=course_name, university_name=cn, fees=fee
            ))
            if usp:
                chunks.append(_c(
                    f"Why choose {cn} for {course_name}: {usp}",
                    "college_usp", course_name=course_name, university_name=cn
                ))
            if schol:
                chunks.append(_c(
                    f"{cn} {course_name} scholarship: {schol}",
                    "scholarship", course_name=course_name,
                    university_name=cn, scholarship_available="yes"
                ))
            for spec in specs:
                chunks.append(_c(
                    f"{cn} {course_name} — {spec} specialisation. Fee: {fee}. EMI: {emi}/month.",
                    "course_specialisation",
                    course_name=course_name, university_name=cn,
                    specialization=spec, fees=fee
                ))
            chunks += _qa(
                f"What is the fee for {course_name} at {cn}?",
                f"{cn} {course_name} costs {fee} total with EMI of {emi} per month.",
                "course_fee_qa", course_name=course_name, university_name=cn
            )

    # ── B. Recommendation guide ────────────────────────────────
    for profile, details in data.get("course_recommendation_guide", {}).items():
        if isinstance(details, dict):
            for sub, advice in details.items():
                chunks.append(_c(
                    f"Course recommendation — {profile}/{sub}: {advice}",
                    "recommendation_guide"
                ))
        elif details:
            chunks.append(_c(
                f"Course recommendation — {profile}: {details}",
                "recommendation_guide"
            ))

    # ── C. Objections (exhaustive atomic) ─────────────────────
    for obj in data.get("objections", []):
        objection = obj.get("objection", "")
        response  = obj.get("response", "")
        keywords  = _j(obj.get("trigger_keywords", []))
        follow_up = obj.get("follow_up", "")
        if not objection:
            continue

        chunks.append(_c(
            f"Objection: {objection}. Response: {response}. Follow-up: {follow_up}",
            "objection_handling"
        ))
        if keywords:
            chunks.append(_c(
                f"When student says '{keywords}' — respond: {response}",
                "objection_handling"
            ))
        chunks += _qa(objection, response, "objection_qa")

        for pt in obj.get("proof_points", []):
            chunks.append(_c(f"Proof: {pt}", "objection_proof"))
        for pt in obj.get("key_points", []):
            chunks.append(_c(f"Key fact: {pt}", "objection_proof"))
        for pt in obj.get("key_facts", []):
            chunks.append(_c(f"Key fact: {pt}", "objection_proof"))
        for pt in obj.get("quality_proof", []):
            chunks.append(_c(f"Online quality proof: {pt}", "objection_proof"))
        for pt in obj.get("reassurance_points", []):
            chunks.append(_c(f"Reassurance: {pt}", "objection_handling"))
        for pt in obj.get("competitive_advantages", []):
            chunks.append(_c(f"Competitive advantage: {pt}", "competitive_positioning"))
        for pt in obj.get("upgrade_reasons", []):
            chunks.append(_c(f"Reason to pursue master's: {pt}", "objection_handling"))

        steps = obj.get("handling_steps", [])
        if steps:
            chunks.append(_c(
                f"Steps to handle '{objection}': {_j(steps, ' → ')}",
                "objection_handling"
            ))

        emi_opts = obj.get("emi_options", {})
        if isinstance(emi_opts, dict):
            for college, emi_val in emi_opts.items():
                chunks.append(_c(f"EMI at {college}: {emi_val}", "fee_emi"))
            chunks.append(_c(
                f"EMI comparison: {_j([f'{k}: {v}' for k, v in emi_opts.items()])}",
                "fee_emi"
            ))

        for q in obj.get("qualification_questions", []):
            chunks.append(_c(f"Qualifying question: {q}", "qualification"))

        roi = obj.get("roi_data", {})
        if roi:
            for k, v in roi.items():
                if not isinstance(v, list):
                    chunks.append(_c(f"ROI fact: {k.replace('_', ' ')}: {v}", "roi_proof"))
            for b in roi.get("intangible_benefits", []):
                chunks.append(_c(f"Benefit of degree: {b}", "roi_proof"))

    # ── D. Urgency triggers ────────────────────────────────────
    for t in data.get("urgency_triggers", []):
        msg  = t.get("message", "")
        when = t.get("when_to_use", "")
        kind = t.get("trigger", "")
        if msg:
            chunks.append(_c(f"Urgency [{kind}]: {msg}. Use when: {when}", "urgency"))
            chunks.append(_c(msg, "urgency"))

    # ── E. Closing scripts ─────────────────────────────────────
    for s in data.get("closing_scripts", []):
        msg   = s.get("message", "")
        stage = s.get("stage", "")
        when  = s.get("when", "")
        if msg:
            chunks.append(_c(f"Closing script [{stage}] when {when}: {msg}", "closing"))
            chunks.append(_c(msg, "closing"))

    # ── F. Success stories (atomic) ───────────────────────────
    for story in data.get("student_profiles_and_outcomes", []):
        profile = story.get("profile", "")
        course  = story.get("course_taken", "")
        before  = story.get("before", "")
        after   = story.get("after", "")
        how     = story.get("how_they_studied", "")
        quote   = story.get("key_quote", "")

        chunks.append(_c(
            f"Success story — {profile}: Took {course}. "
            f"Before: {before}. After: {after}. "
            f"How studied: {how}. Quote: {quote}",
            "success_story"
        ))
        chunks.append(_c(
            f"Real outcome: {profile} went from {before} to {after} after completing {course}.",
            "career_outcomes"
        ))
        if quote:
            chunks.append(_c(
                f"Student says: '{quote}' — {profile}, {course}",
                "testimonial"
            ))
        if how:
            chunks.append(_c(
                f"Studying while working: {profile} — {how}",
                "time_management"
            ))

    # ── G. Statistics ──────────────────────────────────────────
    for k, v in data.get("statistics_and_proof_points", {}).items():
        chunks.append(_c(
            f"Online education statistic — {k.replace('_', ' ')}: {v}",
            "statistics"
        ))

    # ── H. University social proof ─────────────────────────────
    for college, proof in data.get("university_specific_social_proof", {}).items():
        if isinstance(proof, dict):
            for k, v in proof.items():
                chunks.append(_c(
                    f"{college.upper()} — {k.replace('_', ' ')}: {v}",
                    "social_proof", university_name=college.upper()
                ))
            chunks.append(_c(
                f"{college.upper()} proof: {_j([f'{k}: {v}' for k, v in proof.items()])}",
                "social_proof", university_name=college.upper()
            ))

    # ── I. Fear removal ────────────────────────────────────────
    for stmt in data.get("fear_removal_statements", []):
        chunks.append(_c(stmt, "fear_removal"))
        chunks.append(_c(f"Reassurance for hesitant student: {stmt}", "fear_removal"))

    # ── J. ROI data (roi_and_outcomes.json) ───────────────────
    mba_roi = data.get("mba_roi", {})
    if mba_roi:
        inv = mba_roi.get("investment", {})
        ret = mba_roi.get("returns", {})
        for k, v in inv.items():
            chunks.append(_c(f"Online MBA investment — {k.replace('_', ' ')}: {v}", "roi_proof"))
        for k, v in ret.items():
            chunks.append(_c(f"Online MBA return — {k.replace('_', ' ')}: {v}", "salary_data"))
        chunks += _qa(
            "What is the ROI of an online MBA?",
            f"Investment: {inv.get('average_fee_range', '')}. "
            f"Returns: avg salary hike {ret.get('average_salary_hike', '')}.",
            "roi_qa"
        )
        for cr in mba_roi.get("payback_period_by_college", []):
            cn = cr.get("college", "")
            chunks.append(_c(
                f"{cn} MBA ROI: Fee {cr.get('fee', '')}. "
                f"Monthly hike {cr.get('avg_monthly_hike', '')}. "
                f"Payback: {cr.get('payback_months', '')}. "
                f"10-year gain: {cr.get('10_year_gain', '')}.",
                "roi_proof", university_name=cn
            ))
            chunks += _qa(
                f"How long to recover {cn} MBA fees?",
                f"Fee: {cr.get('fee', '')}. Monthly hike: {cr.get('avg_monthly_hike', '')}. "
                f"Payback: {cr.get('payback_months', '')}.",
                "roi_qa", university_name=cn
            )
        for sr in mba_roi.get("roi_by_specialisation", []):
            spec = sr.get("specialisation", "")
            chunks.append(_c(
                f"MBA {spec} ROI: Pre-MBA {sr.get('pre_mba_avg', '')} → "
                f"Post-MBA {sr.get('post_mba_avg', '')}. "
                f"Roles: {_j(sr.get('top_roles', []))}. "
                f"Companies: {_j(sr.get('top_hiring_companies', []))}",
                "salary_data", specialization=spec
            ))
            for co in sr.get("top_hiring_companies", []):
                chunks.append(_c(
                    f"{co} hires MBA {spec} graduates.",
                    "recruiter", specialization=spec
                ))

    bba_roi = data.get("bba_roi", {})
    if bba_roi:
        inv = bba_roi.get("investment", {})
        ret = bba_roi.get("returns", {})
        for k, v in {**inv, **ret}.items():
            chunks.append(_c(f"Online BBA — {k.replace('_', ' ')}: {v}", "roi_proof"))
        for ex in bba_roi.get("payback_examples", []):
            chunks.append(_c(
                f"BBA payback: {ex.get('scenario', '')} → "
                f"After: {ex.get('after_bba', ex.get('after_bca_or_bba', ''))}. "
                f"Payback: {ex.get('payback_period', '')}",
                "roi_proof"
            ))

    mca_roi = data.get("mca_roi", {})
    if mca_roi:
        ret = mca_roi.get("returns", {})
        chunks.append(_c(
            f"Online MCA ROI: Investment {mca_roi.get('investment', '')}. "
            f"Before: {ret.get('avg_salary_before_mca', '')}. "
            f"After: {ret.get('avg_salary_after_mca', '')}. "
            f"Payback: {mca_roi.get('payback_period', '')}.",
            "roi_proof"
        ))

    ovo_fin = data.get("online_vs_offline_financial_proof", {})
    mba_cmp = ovo_fin.get("mba_comparison", {})
    if mba_cmp:
        offline  = mba_cmp.get("offline_mba_true_cost", {})
        online   = mba_cmp.get("online_mba_true_cost", {})
        savings  = mba_cmp.get("savings", "")
        for k, v in offline.items():
            chunks.append(_c(f"Offline MBA hidden cost — {k.replace('_', ' ')}: {v}", "offline_comparison"))
        for k, v in online.items():
            chunks.append(_c(f"Online MBA actual cost — {k.replace('_', ' ')}: {v}", "roi_proof"))
        if savings:
            chunks.append(_c(f"Online MBA savings vs offline: {savings}", "roi_proof"))
            chunks += _qa(
                "How much cheaper is online MBA compared to offline?",
                savings, "roi_qa"
            )

    for ex in data.get("government_job_financial_upgrade", {}).get("examples", []):
        chunks.append(_c(
            f"Govt job salary upgrade with online degree — {ex.get('department', '')}: "
            f"Before: {ex.get('before_pg', ex.get('before', ''))}. "
            f"After: {ex.get('after_pg', ex.get('after', ''))}. "
            f"Hike: {ex.get('monthly_hike', ex.get('impact', ''))}. "
            f"Payback: {ex.get('payback', '')}.",
            "roi_proof"
        ))

    emi_proof = data.get("emi_affordability_proof", {})
    for item in emi_proof.get("monthly_comparison", []):
        chunks.append(_c(
            f"{item.get('college', '')} EMI {item.get('emi', '')} per month — "
            f"compared to: {item.get('compared_to', '')}",
            "fee_emi"
        ))
    if emi_proof.get("key_message"):
        chunks.append(_c(emi_proof["key_message"], "fee_emi"))

    for cid, sd in data.get("scholarship_financial_impact", {}).items():
        if isinstance(sd, dict):
            for k, v in sd.items():
                chunks.append(_c(
                    f"{cid.upper()} scholarship — {k.replace('_', ' ')}: {v}",
                    "scholarship", university_name=cid.upper(), scholarship_available="yes"
                ))

    # ── K. Urgency triggers (urgency_triggers.json) ───────────
    for batch in data.get("batch_calendars", []):
        cn      = batch.get("college", "")
        msg     = batch.get("urgency_message", "")
        lpunest = batch.get("lpunest_deadline_urgency", "")
        spec    = batch.get("specific_pressure", "")
        months  = _j(batch.get("intake_months", []))
        ddl     = batch.get("application_deadline_before_batch", "")
        batches = batch.get("batches_per_year", "")

        if msg:
            chunks.append(_c(f"{cn} enrollment urgency: {msg}", "urgency", university_name=cn))
        if lpunest:
            chunks.append(_c(lpunest, "urgency", university_name=cn))
        if spec:
            chunks.append(_c(f"{cn} high-demand programs: {spec}", "urgency", university_name=cn))
        chunks.append(_c(
            f"{cn} batch info: {batches} batches per year ({months}). "
            f"Apply {ddl} before batch start.",
            "batch_info", university_name=cn
        ))
        chunks += _qa(
            f"When is the next batch for {cn}?",
            f"{cn} has {batches} batches per year starting in {months}. "
            f"Apply at least {ddl} before the batch starts.",
            "batch_qa", university_name=cn
        )

    for sd in data.get("scholarship_deadlines", []):
        cn  = sd.get("college", "")
        msg = sd.get("message", "")
        urg = sd.get("urgency", "")
        sav = sd.get("max_saving", "")
        if msg:
            chunks.append(_c(
                f"{cn} scholarship: {msg} Max saving: {sav}",
                "scholarship", university_name=cn, scholarship_available="yes"
            ))
        if urg:
            chunks.append(_c(f"Scholarship urgency — {cn}: {urg}", "urgency", university_name=cn))

    for arg in data.get("cost_of_delay_arguments", []):
        argument = arg.get("argument", "")
        msg      = arg.get("message", "")
        calc     = arg.get("calculation", {})
        if msg:
            chunks.append(_c(f"Cost of delay — {argument}: {msg}", "urgency"))
            chunks.append(_c(msg, "urgency"))
        for k, v in calc.items():
            if v:
                chunks.append(_c(f"Delay calculation: {k.replace('_', ' ')}: {v}", "roi_proof"))

    for item in data.get("why_now_objection_handling", []):
        student_says = item.get("student_says", "")
        response     = item.get("response", "")
        if student_says and response:
            chunks.append(_c(
                f"When student says '{student_says}': {response}",
                "objection_handling"
            ))
            chunks += _qa(student_says, response, "objection_qa")

    for prog in data.get("seat_scarcity_by_program", []):
        chunks.append(_c(
            f"Seat scarcity — {prog.get('program', '')}: "
            f"Demand: {prog.get('scarcity_level', '')}. "
            f"Reason: {prog.get('reason', '')}. "
            f"{prog.get('message', '')}",
            "urgency"
        ))

    csu = data.get("counsellor_slot_urgency", {})
    if csu.get("message_template"):
        chunks.append(_c(csu["message_template"], "urgency"))
    if csu.get("follow_up_if_hesitant"):
        chunks.append(_c(csu["follow_up_if_hesitant"], "closing"))

    for batch_name, pattern in data.get("seasonal_urgency_patterns", {}).items():
        if isinstance(pattern, dict):
            for k, v in pattern.items():
                if isinstance(v, str):
                    chunks.append(_c(
                        f"Seasonal urgency — {batch_name}/{k}: {v}",
                        "urgency"
                    ))

    return chunks


# ══════════════════════════════════════════════════════════════
# DIRECTORY INGESTION ENGINE
# ══════════════════════════════════════════════════════════════

CATEGORY_MAP = {
    "colleges": flatten_college,
    "courses":  flatten_course,
    "faqs":     flatten_faqs,
    "sales":    flatten_sales,
}

# Batch size for Chroma upserts. Batching matters a lot more now than it did
# with the local SentenceTransformer model: every batch is one network round
# trip to the OpenAI embeddings API, so upserting one chunk at a time would
# mean one HTTP call per chunk (slow, and burns through rate limits fast on
# a knowledge base with thousands of atomic chunks).
UPSERT_BATCH_SIZE = 100


def ingest_directory(
    base_path: str,
    category: str,
    flatten_fn,
    dry_run: bool = False,
) -> int:
    dir_path = Path(base_path) / category
    if not dir_path.is_dir():
        log.warning(f"Directory not found — skipping: {dir_path}")
        return 0

    collection = None if dry_run else get_collection(COLLECTION_NAME)
    total = 0

    for filepath in sorted(dir_path.glob("*.json")):
        short_name = filepath.stem
        try:
            with open(filepath, encoding="utf-8") as f:
                raw = json.load(f)
        except json.JSONDecodeError as exc:
            log.error(f"JSON parse error in {filepath.name}: {exc}")
            continue

        chunks = flatten_fn(raw)
        # Remove empties
        chunks = [c for c in chunks if c.get("text", "").strip()]
        # De-duplicate
        seen, deduped = set(), []
        for c in chunks:
            key = c["text"][:120]
            if key not in seen:
                seen.add(key)
                deduped.append(c)
        chunks = deduped

        if not chunks:
            log.warning(f"  ⚠  No chunks from {filepath.name}")
            continue

        if not dry_run:
            batch_ids, batch_texts, batch_metas = [], [], []

            def _flush():
                if batch_ids:
                    collection.upsert(documents=batch_texts, ids=batch_ids, metadatas=batch_metas)
                    batch_ids.clear()
                    batch_texts.clear()
                    batch_metas.clear()

            for idx, chunk in enumerate(chunks):
                doc_id = f"{category}_{short_name}_{idx}"
                raw_univ = chunk.get("university_name") or chunk.get("college", "all")
                metadata = {
                    "category":              category,
                    "source":                short_name,
                    "topic":                 chunk.get("topic", "general"),
                    "university_name":       SHORT_TO_FULL_NAME.get(raw_univ, raw_univ),
                    "course_name":           chunk.get("course_name", ""),
                    "specialization":        chunk.get("specialization", ""),
                    "degree_type":           chunk.get("degree_type", ""),
                    "fees":                  chunk.get("fees", ""),
                    "scholarship_available": chunk.get("scholarship_available", ""),
                    "placement_available":   chunk.get("placement_available", ""),
                    "chunk_type":            "atomic_fact",
                }
                metadata = {k: v for k, v in metadata.items() if v}

                batch_ids.append(doc_id)
                batch_texts.append(chunk["text"])
                batch_metas.append(metadata)

                if len(batch_ids) >= UPSERT_BATCH_SIZE:
                    _flush()

            _flush()

        total += len(chunks)
        log.info(f"  ✔  {filepath.name}: {len(chunks)} chunks {'(dry-run)' if dry_run else ''}")

    return total


# ══════════════════════════════════════════════════════════════
# MAIN RUNNER
# ══════════════════════════════════════════════════════════════

def run_ingest(
    categories: list | None = None,
    reset: bool = True,
    dry_run: bool = False,
) -> int:
    log.info("=" * 62)
    log.info("  AI Admission Assistant — Knowledge Base Ingestion")
    log.info("=" * 62)
    log.info(f"  Source    : {SHARED_DATA_PATH}")
    log.info(f"  ChromaDB  : {CHROMA_PATH}")
    log.info(f"  Collection: {COLLECTION_NAME}")
    log.info(f"  Embeddings: local sentence-transformers {LOCAL_EMBEDDING_MODEL}")
    if dry_run:
        log.info("  MODE      : DRY RUN (no writes)")
    log.info("=" * 62)

    if reset and not dry_run:
        reset_collection(COLLECTION_NAME)

    targets     = categories or list(CATEGORY_MAP.keys())
    grand_total = 0
    cat_totals  = {}

    for cat in targets:
        fn = CATEGORY_MAP.get(cat)
        if fn is None:
            log.warning(f"Unknown category '{cat}' — skipping")
            continue
        log.info(f"\n→ {cat.upper()}")
        count = ingest_directory(SHARED_DATA_PATH, cat, fn, dry_run=dry_run)
        cat_totals[cat] = count
        grand_total += count
        log.info(f"  Subtotal ({cat}): {count} chunks")

    log.info("\n" + "=" * 62)
    log.info("  BREAKDOWN")
    for cat, cnt in cat_totals.items():
        log.info(f"    {cat:<12}: {cnt:>4} chunks")
    log.info(f"  {'TOTAL':<12}: {grand_total:>4} chunks")
    log.info("=" * 62)
    return grand_total


# ══════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Ingest shared-data JSON files into ChromaDB."
    )
    parser.add_argument(
        "--reset", action="store_true", default=True,
        help="Drop and recreate collection (default True)"
    )
    parser.add_argument(
        "--no-reset", dest="reset", action="store_false",
        help="Upsert into existing collection"
    )
    parser.add_argument(
        "--category", nargs="+",
        choices=list(CATEGORY_MAP.keys()),
        metavar="CAT",
        help="Ingest only these categories. Omit for all."
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=False,
        help="Count chunks without writing to ChromaDB"
    )
    args = parser.parse_args()

    try:
        run_ingest(categories=args.category, reset=args.reset, dry_run=args.dry_run)
    except KeyboardInterrupt:
        log.info("Interrupted.")
        sys.exit(0)