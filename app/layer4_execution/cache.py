"""
Query Cache — Layer 4
Redis-backed cache keyed on the normalised user prompt.
Stores serialised QueryResponse JSON with a configurable TTL.
"""

from __future__ import annotations

import hashlib
import json
from typing import Optional

import redis.asyncio as aioredis
import structlog

from app.config import get_settings

log = structlog.get_logger()

_cache_instance: Optional["QueryCache"] = None


class QueryCache:
    def __init__(self, redis_url: str, ttl: int):
        self._url = redis_url
        self._ttl = ttl
        self._client: Optional[aioredis.Redis] = None

    async def connect(self) -> None:
        self._client = aioredis.from_url(self._url, decode_responses=True)
        log.info("cache.connected")

    async def disconnect(self) -> None:
        if self._client:
            await self._client.aclose()

    def _key(self, prompt: str) -> str:
        digest = hashlib.sha256(prompt.strip().lower().encode()).hexdigest()[:16]
        return f"rag:query:{digest}"

    async def get(self, prompt: str) -> Optional[dict]:
        if not self._client or self._ttl == 0:
            return None
        raw = await self._client.get(self._key(prompt))
        if raw:
            log.debug("cache.hit")
            return json.loads(raw)
        return None

    async def set(self, prompt: str, response, ttl: Optional[int] = None) -> None:
        effective_ttl = ttl or self._ttl
        if not self._client or effective_ttl == 0:
            return
        await self._client.setex(
            self._key(prompt),
            effective_ttl,
            response.model_dump_json(),
        )
        log.debug("cache.set", ttl=effective_ttl)

    async def invalidate(self, prompt: str) -> None:
        if self._client:
            await self._client.delete(self._key(prompt))


def get_cache() -> QueryCache:
    global _cache_instance
    if _cache_instance is None:
        settings = get_settings()
        _cache_instance = QueryCache(settings.redis_url, settings.cache_ttl)
    return _cache_instance
