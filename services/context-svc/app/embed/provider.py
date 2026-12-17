"""Who embeds for a workspace: its OpenAI key and base URL from work-svc (`secrets.openai_key`, R58/R59).

Off (search runs without the vector leg) when `embeddings.provider` is `none`, when NON_AGENTIC is on
(the key is an agentic setting and no workspace text goes to an AI provider), or when the workspace has
no key. The key is kept in memory for `key_cache_s` and never logged.
"""

import time
from dataclasses import dataclass, field

from doublea_common import non_agentic

from ..config import section
from ..utils import work

DEFAULT_BASE_URL = "https://api.openai.com/v1"
_cache: dict[str, tuple[float, Provider | None, str]] = {}


@dataclass(frozen=True)
class Provider:
    base_url: str
    model: str
    dimensions: int
    api_key: str = field(repr=False)

    @property
    def tag(self) -> str:
        """Stored as `emb_model`: another model or size re-embeds."""
        return f"{self.model}@{self.dimensions}"


def conf() -> dict:
    return section("embeddings")


def dimensions() -> int:
    return int(conf().get("dimensions") or 1536)


def enabled() -> bool:
    return (conf().get("provider") or "none").lower() == "openai" and not non_agentic()


async def get(ws: str) -> Provider | None:
    """The workspace's provider, or None (reason in `reason(ws)`)."""
    hit = _cache.get(ws)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    ttl = float(conf().get("key_cache_s") or 60)
    if (conf().get("provider") or "none").lower() != "openai":
        return _keep(ws, None, "embeddings.provider is none", ttl)
    if non_agentic():
        return _keep(ws, None, "NON_AGENTIC is on", ttl)
    try:
        res = await work.call("secrets.openai_key", {"workspace_id": ws})
    except Exception as e:  # noqa: BLE001  (work-svc down: try again soon)
        return _keep(ws, None, f"work-svc: {type(e).__name__}", min(ttl, 15.0))
    key = res.get("api_key")
    if not key:
        return _keep(ws, None, "no OpenAI key (Organization settings)", ttl)
    c = conf()
    p = Provider(base_url=res.get("base_url") or DEFAULT_BASE_URL, model=c.get("model") or "text-embedding-3-small",
                 dimensions=dimensions(), api_key=key)  # fmt: skip
    return _keep(ws, p, "on", ttl)


def _keep(ws: str, p: Provider | None, why: str, ttl: float) -> Provider | None:
    _cache[ws] = (time.monotonic() + ttl, p, why)
    return p


def reason(ws: str) -> str:
    hit = _cache.get(ws)
    return hit[2] if hit else "not checked yet"


def forget(ws: str, why: str | None = None) -> None:
    """The provider refused the key: ask work-svc again after a short pause."""
    _cache[ws] = (time.monotonic() + 30.0, None, why or "refused")
