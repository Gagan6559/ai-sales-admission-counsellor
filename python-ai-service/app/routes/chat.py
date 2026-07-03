"""
app/routes/chat.py
-------------------
KEY FIX: ChatRequest now includes colleges_in_context field.
         Passed through to generate_response_stream so model
         stays consistent with prior recommendations.
"""

import logging
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Any

#  FIXED IMPORT
from app.services.rag_service import generate_response_stream

log    = logging.getLogger(__name__)
router = APIRouter()


# ─── Request / Response models ────────────────────────────────

class ConversationTurn(BaseModel):
    role:    str
    content: str


class ChatRequest(BaseModel):
    message:              str            = Field(..., min_length=1, max_length=2000)
    conversation_history: list[ConversationTurn] = Field(default_factory=list)
    session_lead:         dict[str, Any] = Field(default_factory=dict)
    session_id:           str            = Field(default="default")
    colleges_in_context:  list[str]      = Field(default_factory=list)  # ← NEW


class LeadData(BaseModel):
    name:  str | None = None
    email: str | None = None
    phone: str | None = None
    city:  str | None = None


class ChatResponse(BaseModel):
    message:            str
    lead_data:          LeadData
    colleges_mentioned: list[str]
    intent:             str
    context_used:       int
    model_used:         str = "gpt-4o"


# ─── Standard JSON endpoint ───────────────────────────────────

@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    log.info(f"[{request.session_id}] /chat — {request.message[:80]}")
    try:
        result = await generate_response(
            user_message         = request.message,
            conversation_history = [t.model_dump() for t in request.conversation_history],
            session_lead         = request.session_lead,
        )
        return ChatResponse(
            message            = result["message"],
            lead_data          = LeadData(**result["lead_data"]),
            colleges_mentioned = result.get("colleges_mentioned", []),
            intent             = result.get("intent", "general"),
            context_used       = result.get("context_used", 0),
            model_used         = result.get("model_used", "gpt-4o"),
        )
    except Exception as e:
        log.error(f"[{request.session_id}] /chat error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ─── Streaming SSE endpoint ───────────────────────────────────

@router.post("/chat/stream")
async def chat_stream(request: ChatRequest):
    log.info(
        f"[{request.session_id}] /chat/stream — {request.message[:80]} "
        f"| colleges_ctx={request.colleges_in_context}"
    )

    async def event_generator():
        try:
            async for chunk in generate_response_stream(
                user_message         = request.message,
                conversation_history = [t.model_dump() for t in request.conversation_history],
                session_lead         = request.session_lead,
                colleges_in_context  = request.colleges_in_context,   # ← passed through
            ):
                yield chunk
        except Exception as e:
            log.error(f"[{request.session_id}] Stream error: {e}", exc_info=True)
            import json
            yield f"data: {json.dumps({'error': str(e)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":     "no-cache",
            "Connection":        "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ─── Health ───────────────────────────────────────────────────

@router.get("/health")
async def health():
    from app.services.cache_service import cache_stats
    from db.chroma_client import get_collection
    try:
        docs = get_collection("admission_kb").count()
    except Exception:
        docs = -1
    return {"status": "ok", "service": "python-ai-service", "kb_docs": docs, "cache": cache_stats()}
