"""The one JSON-RPC server of oce-svc (POST /rpc). Only work-svc calls it (docs/api.md).

NON_AGENTIC=TRUE → every call is refused with -32003 (R39). With SERVICE_RPC_TOKEN set, callers must send it.
"""

from doublea_common import non_agentic
from doublea_common.jsonrpc import FORBIDDEN, JsonRpcServer, RpcError, service_guard
from fastapi import Request

NOT_FOUND = -32004


async def guard(request: Request) -> None:
    if non_agentic():
        raise RpcError(FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")
    await service_guard(request)


rpc = JsonRpcServer(guard=guard)
router = rpc.router


def not_found(what: str) -> RpcError:
    return RpcError(NOT_FOUND, f"{what} not found")
