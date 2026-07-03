import chromadb
import os
import logging

log = logging.getLogger(__name__)

CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_db")

_client = None
_collection = None   # cache the collection too

def get_client():
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=CHROMA_PERSIST_DIR)
        log.info(f"ChromaDB PersistentClient initialised at: {CHROMA_PERSIST_DIR}")
    return _client

def get_collection(name: str = "admission_kb"):
    global _collection
    if _collection is None:
        client = get_client()
        _collection = client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )
        log.info(f"ChromaDB collection '{name}' ready — {_collection.count()} docs")
    return _collection

def reset_collection(name: str = "admission_kb"):
    """Call this during re-ingestion to wipe and rebuild."""
    global _collection
    client = get_client()
    try:
        client.delete_collection(name)
        log.info(f"Collection '{name}' deleted for re-ingestion")
    except Exception:
        pass
    _collection = None
    return get_collection(name)