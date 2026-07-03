"""
POST /api/v1/ingest
-------------------
Triggers a full re-ingestion of the knowledge base.
Python owns the KB domain — call this after updating any JSON files.
Secured by a simple API key check.
"""
import os
import logging
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel

log = logging.getLogger(__name__)
router = APIRouter()

INGEST_API_KEY = os.getenv("INGEST_API_KEY", "change-me-in-production")


class IngestResponse(BaseModel):
    success: bool
    chunks_ingested: int
    message: str


@router.post("/ingest", response_model=IngestResponse)
async def trigger_ingest(x_api_key: str = Header(None)):
    if x_api_key != INGEST_API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

    try:
        # Import here to avoid circular imports
        import sys, os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
        from scripts.ingest import run_ingest
        total = run_ingest()
        log.info(f"Re-ingestion complete: {total} chunks")
        return IngestResponse(
            success=True,
            chunks_ingested=total,
            message=f"Knowledge base reloaded — {total} chunks ingested."
        )
    except Exception as e:
        log.error(f"Ingest failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/ingest/status")
async def ingest_status():
    """Returns current KB document count."""
    from db.chroma_client import get_collection
    col = get_collection("admission_kb")
    return {"collection": "admission_kb", "documents": col.count()}