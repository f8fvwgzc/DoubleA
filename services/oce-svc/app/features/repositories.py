"""Repositories of a control namespace for code runs (R91): what runners/repo.py needs to clone and push."""

from ..models import Space
from ..utils import crypto, egress, spaces


async def credentials(space: Space, key: str | None) -> dict:
    """`{"github": {...}}` for the runner, or {} for a run without a repository."""
    if not key:
        return {}
    r = await spaces.resource(space.id, "repository", key)
    if r is None:
        raise RuntimeError(f"repository '{key}' is not in this namespace any more")
    s = r.spec
    await egress.check(s["url"])  # the name may point somewhere else than when it was saved
    if s.get("api_url"):
        await egress.check(s["api_url"])
    return {"github": {"token": crypto.reveal(r.secret) if r.secret else None, "repo": s["repo"], "host": s["host"],
                       "url": s["url"], "default_branch": s["default_branch"], "api": s.get("api_url"),
                       "pull_requests": s["pull_requests"]}}  # fmt: skip
