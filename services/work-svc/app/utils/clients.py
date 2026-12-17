"""JSON-RPC clients for the internal services (work-svc → context-svc, oce-svc)."""

from functools import lru_cache

lazy from doublea_common.jsonrpc import JsonRpcClient

from ..config import settings


@lru_cache
def context() -> JsonRpcClient:
    return JsonRpcClient(settings().context_svc_url, timeout=30)


@lru_cache
def oce(timeout: float = 120) -> JsonRpcClient:
    return JsonRpcClient(settings().oce_svc_url, timeout=timeout)
