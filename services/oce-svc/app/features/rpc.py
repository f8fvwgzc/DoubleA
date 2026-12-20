"""The one JSON-RPC server of oce-svc (POST /rpc). Only work-svc calls it (docs/api.md).

NON_AGENTIC=TRUE → every call is refused with -32003 (R39). With SERVICE_RPC_TOKEN set, callers must send it.
"""

import os

from doublea_common import non_agentic
from doublea_common.jsonrpc import FORBIDDEN, JsonRpcServer, RpcError, service_guard
from fastapi import Request

from ..config import settings

NOT_FOUND = -32004


def closed() -> bool:
    """No SERVICE_RPC_TOKEN: /rpc has no lock of its own. Next to the control API (R91), which other services reach
    over the network, that is only for a developer's machine (DOUBLEA_DEV=TRUE)."""
    env = os.environ
    return bool(settings().oce_admin_key and not env.get("SERVICE_RPC_TOKEN")) and (
        env.get("DOUBLEA_DEV", "").upper() != "TRUE"
    )


async def guard(request: Request) -> None:
    if non_agentic():
        raise RpcError(FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")
    if closed():
        raise RpcError(FORBIDDEN, "/rpc is closed: set SERVICE_RPC_TOKEN here and in work-svc")
    await service_guard(request)


rpc = JsonRpcServer(guard=guard)
router = rpc.router


def not_found(what: str) -> RpcError:
    return RpcError(NOT_FOUND, f"{what} not found")
