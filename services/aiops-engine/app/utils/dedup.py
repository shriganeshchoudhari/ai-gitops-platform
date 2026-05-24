"""AIOps Engine — Alert Deduplication
Prevents the same alert from triggering multiple remediations in a short window.
Uses Redis for distributed dedup; falls back to in-memory dict if Redis unavailable.
"""
import logging, time
from typing import Optional
logger = logging.getLogger(__name__)

try:
    import redis.asyncio as redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False


class DeduplicationService:
    """
    Distributed alert deduplication with TTL-based expiry.
    Redis primary, in-memory fallback for local development.
    """
    def __init__(self):
        self._redis: Optional[object] = None
        self._local_cache: dict = {}  # key -> expiry_timestamp
        self._ttl = 300  # 5 minutes default

    async def _get_redis(self):
        if not REDIS_AVAILABLE or self._redis:
            return self._redis
        try:
            from app.core.config import settings
            self._redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
            await self._redis.ping()
            logger.info("Connected to Redis for deduplication")
        except Exception as e:
            logger.warning(f"Redis unavailable, using in-memory dedup: {e}")
            self._redis = None
        return self._redis

    async def is_duplicate(self, key: str) -> bool:
        r = await self._get_redis()
        if r:
            try:
                return bool(await r.exists(f"dedup:{key}"))
            except Exception:
                pass
        # In-memory fallback
        expiry = self._local_cache.get(key, 0)
        return time.time() < expiry

    async def mark_seen(self, key: str, ttl_seconds: int = 300):
        r = await self._get_redis()
        if r:
            try:
                await r.setex(f"dedup:{key}", ttl_seconds, "1")
                return
            except Exception:
                pass
        # In-memory fallback
        self._local_cache[key] = time.time() + ttl_seconds
        # Purge expired entries periodically
        if len(self._local_cache) > 1000:
            now = time.time()
            self._local_cache = {k: v for k, v in self._local_cache.items() if v > now}
