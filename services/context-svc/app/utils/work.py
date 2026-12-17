"""JSON-RPC to work-svc: sync feed, repository status, and Cedar decisions for agents (R29)."""

import time
from functools import lru_cache

lazy from doublea_common.jsonrpc import JsonRpcClient

from ..config import section

_decisions: dict[tuple, tuple[float, bool]] = {}


@lru_cache
def client() -> JsonRpcClient:
    return JsonRpcClient(section("sync").get("work_svc") or "http://127.0.0.1:8100", timeout=60)


async def call(method: str, params: dict) -> dict:
    return await client().call(method, params) or {}


async def allowed(agent_id: str, action: str, resource_type: str, resource_id: str) -> bool:
    """Cedar decision from work-svc (`authz.check`), cached briefly. Errors deny."""
    key = (agent_id, action, resource_type, resource_id)
    ttl = float(section("agents").get("decision_cache_s") or 30)
    hit = _decisions.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    try:
        res = await call(
            "authz.check",
            {
                "agent_id": agent_id,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
            },
        )
        ok = bool(res.get("allowed"))
    except Exception:  # noqa: BLE001  (no decision is a deny)
        ok = False
    _decisions[key] = (time.monotonic() + ttl, ok)
    return ok
