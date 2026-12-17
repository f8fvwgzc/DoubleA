"""JSON-RPC clients: work-svc (agent tools with the run token, secrets) and context-svc (context packs, R29).

oce-svc never touches work-svc tables (R38): every result goes back through these calls, and work-svc checks Cedar
with the agent as principal on each one (R33).
"""

from functools import lru_cache
from typing import Any

lazy from doublea_common.jsonrpc import JsonRpcClient

from ..config import settings


@lru_cache
def work() -> JsonRpcClient:
    return JsonRpcClient(settings().work_svc_url, timeout=60)


@lru_cache
def context() -> JsonRpcClient:
    return JsonRpcClient(settings().context_svc_url, timeout=30)


async def as_agent(method: str, run_token: str, **params: Any) -> Any:
    """A work-svc method that acts as the run's agent. The token decides who; work-svc's Cedar decides if."""
    return await work().call(method, {"run_token": run_token, **params})


async def context_pack(workspace_id: str, issue_id: str, agent_id: str) -> dict | None:
    """Layer 6 of the prompt. Missing context-svc is not fatal: the run goes on without a pack."""
    try:
        return await context().call(
            "context.issue", {"workspace_id": workspace_id, "issue_id": issue_id, "agent_id": agent_id}
        )
    except Exception:  # noqa: BLE001
        return None
