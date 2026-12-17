"""One shared async Redis client (pub/sub for realtime, token revocation)."""

from functools import lru_cache

lazy from redis.asyncio import Redis

from ..config import settings


@lru_cache
def redis() -> Redis:
    return Redis.from_url(settings().redis_url, decode_responses=True)
