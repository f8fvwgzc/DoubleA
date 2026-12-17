"""OpenAI-compatible embeddings API (`POST {base_url}/embeddings`) with retries.

The key comes from work-svc per workspace (embed/provider.py). It is sent as a bearer token only:
never logged, and masked out of error messages.
"""

import asyncio
import random
import re

lazy import httpx

RETRY = {408, 409, 429, 500, 502, 503, 504}
_KEYLIKE = re.compile(r"sk-[A-Za-z0-9_\-*]{6,}")


class EmbeddingError(Exception):
    """Refused by the provider (bad key, unknown model, bad input) or still failing after retries."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


async def embed(
    texts: list[str],
    *,
    api_key: str,
    base_url: str,
    model: str,
    dimensions: int,
    seconds: float = 60.0,
    tries: int = 5,
) -> list[list[float]]:
    """One vector per text, in order. Raises EmbeddingError."""
    if not texts:
        return []
    body: dict = {"model": model, "input": texts, "encoding_format": "float"}
    if model.startswith("text-embedding-3"):
        body["dimensions"] = dimensions  # these models shorten on request; older ones have a fixed size
    url = base_url.rstrip("/") + "/embeddings"
    headers = {"Authorization": f"Bearer {api_key}"}
    delay, err = 1.0, EmbeddingError("embeddings API not called")
    for attempt in range(tries):
        try:
            async with httpx.AsyncClient(timeout=seconds) as c:
                r = await c.post(url, json=body, headers=headers)
        except httpx.TransportError as e:  # timeouts included
            err = EmbeddingError(f"embeddings API unreachable: {type(e).__name__}")
        else:
            if r.status_code == 200:
                return _vectors(r.json(), len(texts), dimensions)
            err = EmbeddingError(f"embeddings API {r.status_code}: {_message(r, api_key)}", r.status_code)
            if r.status_code not in RETRY:
                raise err
            delay = max(delay, _retry_after(r))
        if attempt + 1 < tries:
            await asyncio.sleep(delay * (1 + random.random() / 4))
            delay = min(delay * 2, 30.0)
    raise err


def _vectors(payload: dict, n: int, dimensions: int) -> list[list[float]]:
    data = sorted(payload.get("data") or [], key=lambda d: d.get("index", 0))
    vecs = [d.get("embedding") or [] for d in data]
    if len(vecs) != n or any(len(v) != dimensions for v in vecs):
        got = len(vecs[0]) if vecs else 0
        raise EmbeddingError(f"embeddings API returned {len(vecs)}×{got}, expected {n}×{dimensions}")
    return vecs


def _message(r, api_key: str) -> str:
    try:
        msg = str(r.json().get("error", {}).get("message") or r.text)
    except ValueError:
        msg = r.text
    return _KEYLIKE.sub("sk-***", msg.replace(api_key, "***"))[:240]


def _retry_after(r) -> float:
    try:
        return min(float(r.headers.get("retry-after") or 0), 60.0)
    except ValueError:
        return 0.0
