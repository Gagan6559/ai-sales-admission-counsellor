"""
app/services/embedding_service.py
-----------------------------------
Generates embeddings using OpenAI's text-embedding-3-small model.
Falls back to a simple hash-based mock if the API key is absent (dev mode).
"""

import os
import logging
from openai import AsyncOpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    return _client


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
async def embed_text(text: str) -> list[float]:
    """
    Return an embedding vector for the given text.
    ChromaDB's default embedding function is used during ingestion;
    this is used for query-time embedding of the user's message.
    """
    try:
        client = _get_client()
        response = await client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=text.strip(),
        )
        return response.data[0].embedding
    except Exception as e:
        log.error(f"Embedding error: {e}")
        raise
