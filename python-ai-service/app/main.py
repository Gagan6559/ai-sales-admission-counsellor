"""
app/main.py
"""

import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "../../.env"))

from app.routes.chat import router as chat_router
from app.routes.ingest import router as ingest_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("🚀 Python AI Service starting…")
    try:
        from db.chroma_client import get_collection
        col = get_collection("admission_kb")
        count = col.count()
        log.info(f"✅ ChromaDB ready — {count} documents in 'admission_kb' collection")
        if count == 0:
            log.warning("⚠️  ChromaDB collection is EMPTY. Run 'python scripts/ingest.py'")
    except Exception as e:
        log.error(f"❌ ChromaDB connection error: {e}")
    yield
    log.info("👋 Python AI Service shutting down…")


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Admission Assistant – Python AI Service",
        description="RAG-powered admission counselling engine",
        version="1.0.0",
        lifespan=lifespan,
    )

    allowed_origins = os.getenv("PYTHON_ALLOWED_ORIGINS", "*").split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Routes — all registered inside create_app where app exists ──
    app.include_router(chat_router,   prefix="/api/v1", tags=["Chat"])
    app.include_router(ingest_router, prefix="/api/v1", tags=["Ingestion"])

    return app


app = create_app()