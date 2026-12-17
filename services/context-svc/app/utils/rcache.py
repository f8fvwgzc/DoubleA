"""Redis cache shared by context-svc processes (R69): embedding vectors, keyed by what produced them.

`ctx:emb:{model@dims}:{provider}:{sha256 of the text}` → float32 bytes (6 KB for 1536-d). The provider part
is a hash of the base URL, so two endpoints serving a model of the same name never share vectors. Same
text → same vector, so a re-index, another replica or another workspace embedding identical text costs no
API call. Nothing here is a record: the vector of record lives on the Neo4j node.

Fail-open: Redis down or slow → every lookup is a miss and writes are skipped for `retry_after_s`.
"""

import hashlib
import logging
import time
from array import array

lazy from redis import asyncio as aioredis

from ..config import section

log = logging.getLogger("rcache")
_client: aioredis.Redis | None = None
_down_until = 0.0


def conf() -> dict:
    return section("cache")


def _redis() -> aioredis.Redis | None:
    global _client
    url = conf().get("redis")
    if not url or time.monotonic() < _down_until:
        return None
    if _client is None:
        _client = aioredis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
    return _client


def _failed(e: Exception) -> None:
    global _down_until
    if time.monotonic() >= _down_until:
        log.warning("redis cache off for a while: %s", type(e).__name__)
    _down_until = time.monotonic() + float(conf().get("retry_after_s") or 30)


def key(kind: str, tag: str, base_url: str, text_hash: str) -> str:
    prov = hashlib.sha256(base_url.rstrip("/").encode()).hexdigest()[:10]
    return f"ctx:{kind}:{tag}:{prov}:{text_hash}"


def pack(vec: list[float]) -> bytes:
    return array("f", vec).tobytes()


def unpack(raw: bytes, dims: int) -> list[float] | None:
    if len(raw) != 4 * dims:
        return None  # another size under the same key (should not happen): treat as a miss
    a = array("f")
    a.frombytes(raw)
    return a.tolist()


async def get_vectors(keys: list[str], dims: int) -> dict[str, list[float]]:
    """The cached vectors among `keys` (missing ones are left out)."""
    r = _redis()
    if r is None or not keys:
        return {}
    try:
        raws = await r.mget(keys)
    except Exception as e:  # noqa: BLE001  (cache only: a miss)
        _failed(e)
        return {}
    out = {}
    for k, raw in zip(keys, raws, strict=True):
        if raw and (v := unpack(raw, dims)) is not None:
            out[k] = v
    return out


async def set_vectors(items: dict[str, list[float]], ttl_s: int) -> None:
    r = _redis()
    if r is None or not items:
        return
    try:
        async with r.pipeline(transaction=False) as p:
            for k, v in items.items():
                p.set(k, pack(v), ex=ttl_s)
            await p.execute()
    except Exception as e:  # noqa: BLE001
        _failed(e)


def embedding_ttl() -> int:
    return int(float(conf().get("embedding_ttl_days") or 30) * 86400)


def query_ttl() -> int:
    return int(conf().get("query_ttl_s") or 86400)
