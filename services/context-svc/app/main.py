"""context-svc: the context graph (Neo4j Community).

work-svc writes every change here (workspace, team, project, milestone, issue, task, comment,
user and their relations). Agents and the UI read relationships back.
JSON-RPC at /rpc (graph.apply, graph.neighbors, graph.stats, graph.cypher_read) + REST mirrors.
"""
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from neo4j import AsyncGraphDatabase
from pydantic import BaseModel, Field

from doublea_common.jsonrpc import JsonRpcServer, RpcError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("context-svc")

LABELS = {"Workspace", "Team", "Project", "Milestone", "Issue", "Task", "Comment", "User", "Label", "Agent", "Skill"}
REL_RE = re.compile(r"^[A-Z][A-Z_]{1,40}$")

user, _, password = os.environ.get("NEO4J_AUTH", "neo4j/neo4j").partition("/")
driver = AsyncGraphDatabase.driver(os.environ.get("NEO4J_URI", "bolt://neo4j:7687"), auth=(user, password))


class NodeRef(BaseModel):
    label: str
    id: str


class Node(NodeRef):
    props: dict[str, Any] = {}


class Edge(BaseModel):
    from_: NodeRef = Field(alias="from")
    rel: str
    to: NodeRef
    props: dict[str, Any] = {}


class ApplyIn(BaseModel):
    nodes: list[Node] = []
    edges: list[Edge] = []
    deletes: list[NodeRef] = []


def _label(lbl: str) -> str:
    if lbl not in LABELS:
        raise RpcError(-32602, f"unknown label {lbl}")
    return lbl


async def ensure_schema() -> None:
    async with driver.session() as s:
        for lbl in LABELS:
            await s.run(f"CREATE CONSTRAINT {lbl.lower()}_id IF NOT EXISTS FOR (n:{lbl}) REQUIRE n.id IS UNIQUE")


@asynccontextmanager
async def lifespan(_: FastAPI):
    import asyncio

    for attempt in range(40):
        try:
            await ensure_schema()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("neo4j not ready (%s), retry %d", e, attempt)
            await asyncio.sleep(3)
    yield
    await driver.close()


app = FastAPI(title="DoubleA context-svc", version="0.1.0", lifespan=lifespan)
rpc = JsonRpcServer()


async def apply(body: ApplyIn) -> dict:
    """Upsert nodes, upsert relations (MERGE), delete nodes. One transaction."""
    async with driver.session() as s:

        async def tx(t):
            for n in body.nodes:
                await t.run(f"MERGE (n:{_label(n.label)} {{id:$id}}) SET n += $props, n.updated_at = datetime()", id=n.id, props=n.props)
            for e in body.edges:
                if not REL_RE.match(e.rel):
                    raise RpcError(-32602, f"bad relation {e.rel}")
                await t.run(
                    f"MERGE (a:{_label(e.from_.label)} {{id:$a}}) MERGE (b:{_label(e.to.label)} {{id:$b}}) "
                    f"MERGE (a)-[r:{e.rel}]->(b) SET r += $props",
                    a=e.from_.id, b=e.to.id, props=e.props,
                )
            for d in body.deletes:
                await t.run(f"MATCH (n:{_label(d.label)} {{id:$id}}) DETACH DELETE n", id=d.id)

        await s.execute_write(tx)
    return {"nodes": len(body.nodes), "edges": len(body.edges), "deletes": len(body.deletes)}


@rpc.method("graph.apply")
async def rpc_apply(body: ApplyIn) -> dict:
    return await apply(body)


async def neighbors(label: str, id: str, depth: int = 1, limit: int = 200) -> dict:
    depth = max(1, min(depth, 3))
    async with driver.session() as s:
        res = await s.run(
            f"MATCH p=(n:{_label(label)} {{id:$id}})-[*1..{depth}]-(m) RETURN p LIMIT $limit", id=id, limit=limit
        )
        nodes: dict[str, dict] = {}
        edges: set[tuple] = set()
        async for rec in res:
            path = rec["p"]
            for nd in path.nodes:
                lbl = next(iter(nd.labels), "Node")
                nodes[nd.element_id] = {"label": lbl, **dict(nd)}
            for r in path.relationships:
                edges.add((dict(r.start_node).get("id"), r.type, dict(r.end_node).get("id")))
    for n in nodes.values():
        n.pop("updated_at", None)
    return {"nodes": list(nodes.values()), "edges": [{"from": a, "rel": r, "to": b} for a, r, b in edges]}


@rpc.method("graph.neighbors")
async def rpc_neighbors(label: str, id: str, depth: int = 1, limit: int = 200) -> dict:
    return await neighbors(label, id, depth, limit)


async def stats() -> dict:
    async with driver.session() as s:
        res = await s.run("MATCH (n) RETURN labels(n)[0] AS label, count(*) AS c")
        counts = {r["label"]: r["c"] async for r in res}
        rel = await (await s.run("MATCH ()-[r]->() RETURN count(r) AS c")).single()
    return {"nodes": counts, "relationships": rel["c"] if rel else 0}


@rpc.method("graph.stats")
async def rpc_stats() -> dict:
    return await stats()


@rpc.method("graph.cypher_read")
async def rpc_cypher(query: str, params: dict | None = None) -> list[dict]:
    """Read-only Cypher for agents (runs in a READ transaction, writes are rejected by Neo4j)."""
    async with driver.session() as s:

        async def tx(t):
            res = await t.run(query, **(params or {}))
            return [r.data() async for r in res][:500]

        return await s.execute_read(tx)


app.include_router(rpc.router)


@app.get("/healthz", tags=["system"])
async def healthz() -> dict:
    try:
        await driver.verify_connectivity()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, str(e)) from e
    return {"ok": True}


@app.post("/api/v1/graph/apply", tags=["graph"])
async def rest_apply(body: ApplyIn) -> dict:
    return await apply(body)


@app.get("/api/v1/graph/{label}/{id}/neighbors", tags=["graph"])
async def rest_neighbors(label: str, id: str, depth: int = 1) -> dict:
    try:
        return await neighbors(label, id, depth)
    except RpcError as e:
        raise HTTPException(400, e.message) from e


@app.get("/api/v1/graph/stats", tags=["graph"])
async def rest_stats() -> dict:
    return await stats()
