"""JSON-RPC (POST /rpc), internal only: work-svc, oce-svc and agents through oce-svc.

graph.*     ingest (work-svc pushes), rebuild, status, plan/apply (schema as code), stats, neighbors, query
ontology.*  describe, render (schema text for agents)
search.*    query (R30; work-svc filters results with Cedar)
embeddings.* status, backfill (vector leg; the workspace OpenAI key comes from work-svc)
Agent, code and repository methods are registered by features/agent.py and features/repos.py.
"""

from typing import Any

from doublea_common.jsonrpc import JsonRpcServer, RpcError, service_guard

from ..config import ontology, stored_queries
from ..embed import worker as embedder
from ..graph import db, ingest, schema
from ..ontology.model import OntologyError
from . import search

rpc = JsonRpcServer(guard=service_guard)


@rpc.method("graph.ingest")
async def graph_ingest(events: list[dict]) -> dict:
    return await ingest.ingest(events)


@rpc.method("graph.rebuild")
async def graph_rebuild(workspace_id: str | None = None, wait: bool = False) -> dict:
    if wait:
        return await ingest.rebuild(workspace_id)
    return {"started": ingest.start_rebuild(workspace_id)}


@rpc.method("graph.status")
async def graph_status() -> dict:
    t = ingest.state.get("rebuild")
    return {
        "last_sync_id": await ingest.last_sync_id(),
        "rebuild": "running" if t and not t.done() else ("done" if t else "never"),
        "refused_events": ingest.state["errors"],
    }


@rpc.method("graph.plan")
async def graph_plan() -> dict:
    return await schema.plan()


@rpc.method("graph.apply")
async def graph_apply(prune: bool = False) -> dict:
    return await schema.apply(prune)


@rpc.method("graph.stats")
async def graph_stats(workspace_id: str | None = None) -> dict:
    where = "WHERE n.ws = $ws " if workspace_id else ""
    nodes = await db.read(
        f"MATCH (n) {where}UNWIND labels(n) AS label RETURN label, count(*) AS n ORDER BY label",
        ws=workspace_id,
    )
    rels = await db.read(
        f"MATCH (n)-[r]->() {where}RETURN type(r) AS type, count(*) AS n ORDER BY type", ws=workspace_id
    )
    return {
        "nodes": {r["label"]: r["n"] for r in nodes},
        "edges": {r["type"]: r["n"] for r in rels},
        "edge_types_used": len(rels),
        "edge_types_declared": len(ontology().edges),
    }


@rpc.method("graph.neighbors")
async def graph_neighbors(label: str, id: str, workspace_id: str, limit: int = 50) -> list[dict]:
    ontology().node(label)  # only ontology labels reach Cypher
    return await db.read(
        f"MATCH (n:{label} {{id: $id}})-[r]-(m) WHERE coalesce(m.ws, $ws) = $ws "
        "RETURN type(r) AS rel, startNode(r) = n AS out, labels(m)[0] AS label, "
        "m {.id, .name, .title, .identifier, .path, .qualified_name} AS node LIMIT $limit",
        id=id, ws=workspace_id, limit=min(limit, 500),
    )  # fmt: skip


@rpc.method("graph.query")
async def graph_query(name: str, workspace_id: str, params: dict[str, Any] | None = None) -> list[dict]:
    """Run a stored, read-only query (graph/queries/<name>.cypher). `ws` is always bound."""
    q = stored_queries().get(name)
    if q is None:
        raise RpcError(-32004, f"no stored query {name!r}", {"available": sorted(stored_queries())})
    return await db.read(q, **{**(params or {}), "ws": workspace_id})


@rpc.method("ontology.describe")
async def ontology_describe() -> dict:
    o = ontology()
    return {
        **o.summary(),
        "edges": [{"name": e.name, "rel": e.rel, "from": e.src, "to": e.dst, "feed": e.feed, "graph": e.graph}
                  for e in o.edges.values()],  # fmt: skip
        "queries": sorted(stored_queries()),
    }


@rpc.method("ontology.render")
async def ontology_render(types: list[str] | None = None) -> dict:
    try:
        for t in types or []:
            ontology().node(t)
    except OntologyError as e:
        raise RpcError(-32602, str(e)) from e
    return {"schema": ontology().render(set(types) if types else None)}


@rpc.method("search.query")
async def search_query(workspace_id: str, q: str, kinds: list[str] | None = None, limit: int = 20) -> dict:
    return await search.query(workspace_id, q, kinds, limit)


@rpc.method("embeddings.status")
async def embeddings_status(workspace_id: str) -> dict:
    """On/off and why, model, per label: total, embedded, pending."""
    return await embedder.status(workspace_id)


@rpc.method("embeddings.backfill")
async def embeddings_backfill(workspace_id: str | None = None, recheck: bool = False) -> dict:
    """Embed everything pending now (every workspace by default); `recheck` hashes every node."""
    return await embedder.backfill(workspace_id, recheck)
