"""context-svc: the typed context graph (R25–R30).

work-svc pushes events (graph.ingest) after each Postgres commit; this service maps them onto the
ontology in Neo4j, indexes repositories (tree-sitter + NetworkX analysis), and serves search and
agent knowledge over JSON-RPC (POST /rpc). Internal only: never routed by the ingress.
"""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import ontology
from .docs import worker as docs
from .embed import worker as embedder
from .features import agent, repos, rpc  # noqa: F401  (registers RPC methods)
from .graph import db, ingest, schema
from .repos import jobs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("context-svc")


@asynccontextmanager
async def lifespan(_: FastAPI):
    ontology()  # fail fast on a bad schema
    tasks = []
    try:
        res = await schema.apply(prune=False)
        log.info("graph schema: %s created", res.get("created"))
        tasks.append(asyncio.create_task(ingest.loop(), name="catch-up"))
        ingest.start_catch_up()
        tasks.append(asyncio.create_task(embedder.loop(), name="embedder"))
        tasks.append(asyncio.create_task(docs.loop(), name="documents"))
    except Exception as e:  # noqa: BLE001  (Neo4j down: serve /healthz, retry on the next start)
        log.warning("Neo4j not ready: %s", e)
    tasks.append(asyncio.create_task(jobs.worker(), name="index-worker"))
    tasks.append(asyncio.create_task(jobs.resume_soon(), name="index-resume"))
    yield
    for t in tasks:
        t.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await t
    await db.close()


app = FastAPI(title="DoubleA context-svc", version="0.4.0", lifespan=lifespan)
app.include_router(rpc.rpc.router)


@app.get("/healthz", tags=["system"])
async def healthz() -> dict:
    try:
        await db.read("RETURN 1 AS ok")
        neo4j = "ok"
    except Exception as e:  # noqa: BLE001
        neo4j = f"down: {type(e).__name__}"
    o = ontology()
    return {"status": "ok", "neo4j": neo4j, "node_types": len(o.nodes), "edge_types": len(o.edges),
            "last_sync_id": await ingest.last_sync_id() if neo4j == "ok" else None,
            "index_queue": jobs.queue.qsize()}  # fmt: skip
