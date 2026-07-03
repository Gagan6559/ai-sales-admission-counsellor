"""
app/services/cache_service.py
-------------------------------
Redis-backed semantic response cache.
Caches full OpenAI responses for identical (normalised) queries.
Cache hit = ~5ms instead of 2-8 seconds.
"""

import redis
import hashlib
import json
import os
import logging

log = logging.getLogger(__name__)

REDIS_URL  = os.getenv("REDIS_URL",            "redis://localhost:6379")
CACHE_TTL  = int(os.getenv("RESPONSE_CACHE_TTL", "3600"))   # 1 hour default

_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is None:
        try:
            _redis_client = redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=2)
            _redis_client.ping()
            log.info(f"[Cache] Redis connected at {REDIS_URL}")
        except Exception as e:
            log.warning(f"[Cache] Redis unavailable — caching disabled: {e}")
            _redis_client = None
    return _redis_client


def _make_key(message: str) -> str:
    """Normalise query and hash it for a stable cache key."""
    normalised = " ".join(message.lower().strip().split())
    digest     = hashlib.sha256(normalised.encode()).hexdigest()[:20]
    return f"resp:cache:{digest}"


def get_cached(message: str) -> dict | None:
    """Return cached response dict, or None on miss / Redis unavailable."""
    r = _get_redis()
    if not r:
        return None
    try:
        raw = r.get(_make_key(message))
        if raw:
            log.info(f"[Cache] HIT: {message[:60]}")
            return json.loads(raw)
        log.debug(f"[Cache] MISS: {message[:60]}")
        return None
    except Exception as e:
        log.warning(f"[Cache] get error: {e}")
        return None


def set_cached(message: str, response: dict) -> None:
    """Store a response in Redis with TTL."""
    r = _get_redis()
    if not r:
        return
    try:
        r.setex(_make_key(message), CACHE_TTL, json.dumps(response))
        log.info(f"[Cache] STORED (TTL={CACHE_TTL}s): {message[:60]}")
    except Exception as e:
        log.warning(f"[Cache] set error: {e}")


def invalidate_all() -> int:
    """Wipe all cached responses — call after re-ingestion."""
    r = _get_redis()
    if not r:
        return 0
    try:
        keys = r.keys("resp:cache:*")
        if keys:
            r.delete(*keys)
        log.info(f"[Cache] Invalidated {len(keys)} cached responses")
        return len(keys)
    except Exception as e:
        log.warning(f"[Cache] invalidate error: {e}")
        return 0


def cache_stats() -> dict:
    """Return cache key count for monitoring."""
    r = _get_redis()
    if not r:
        return {"status": "unavailable"}
    try:
        keys = r.keys("resp:cache:*")
        return {"status": "ok", "cached_responses": len(keys), "ttl_seconds": CACHE_TTL}
    except Exception as e:
        return {"status": "error", "error": str(e)}
