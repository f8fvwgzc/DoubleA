"""Clients for other services. work-svc talks to them with JSON-RPC (and REST for streams)."""
import asyncio
import logging

from doublea_common.jsonrpc import JsonRpcClient

from ..config import settings

log = logging.getLogger("clients")

context = JsonRpcClient(settings().context_svc_url, timeout=10)
oce = JsonRpcClient(settings().oce_svc_url, timeout=120)

_bg: set[asyncio.Task] = set()


def graph_sync(nodes: list[dict], edges: list[dict] | None = None, deletes: list[dict] | None = None) -> None:
    """Fire-and-forget write to context-svc (Neo4j). The work DB stays the source of truth;
    a failed sync is logged and does not fail the user's request."""

    async def run():
        try:
            await context.call("graph.apply", {"nodes": nodes, "edges": edges or [], "deletes": deletes or []})
        except Exception as e:  # noqa: BLE001
            log.warning("graph sync failed: %s", e)

    t = asyncio.create_task(run())
    _bg.add(t)
    t.add_done_callback(_bg.discard)


def node(label: str, id, **props) -> dict:
    return {"label": label, "id": str(id), "props": {k: _plain(v) for k, v in props.items() if v is not None}}


def edge(src_label: str, src, rel: str, dst_label: str, dst) -> dict:
    return {"from": {"label": src_label, "id": str(src)}, "rel": rel, "to": {"label": dst_label, "id": str(dst)}}


def _plain(v):
    if hasattr(v, "value"):
        return v.value
    if isinstance(v, (str, int, float, bool)):
        return v
    return str(v)
