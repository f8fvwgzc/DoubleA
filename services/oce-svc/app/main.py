"""oce-svc: the agent runtime adapter (specs/oce-svc.md, docs/).

Chat, propose and plan runs go to OpenClaw Enterprise (R88: utils/occ*.py, runners/oce.py); Codex app-server
runs code in a per-run sandbox container. oce-svc owns the agent registry, prompt assembly, the run scheduler, live run control and the
event stream. Only work-svc calls it: JSON-RPC on /rpc, SSE on /v1/runs/{id}/events. Codex calls /mcp.

With OCC configured, two loops keep OpenClaw Enterprise in line with the agents and the OpenAI settings (R90):
reconcile (utils/occ_sync.py) and idle stop (utils/occ_agents.py). At start, deploys that a process before this one
left under way are followed again (utils/occ_deploy.py). At stop, this process's leases on OCE Agents end.

NON_AGENTIC=TRUE → every route refuses (403 / JSON-RPC -32003); no worker and no OCE loop starts (R39).
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from doublea_common import non_agentic
from fastapi import FastAPI

from . import scheduler  # importing .features registers their RPC methods
from .features import mcp, model_sync, proposals, registry, runs, stream  # noqa: F401  # fmt: skip
from .features.rpc import router as rpc_router
from .utils import occ, occ_agents, occ_deploy, occ_sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("oce-svc")


async def _seed() -> None:
    from .seeds import seed

    for attempt in range(30):
        try:
            await seed()
            return
        except Exception as e:  # noqa: BLE001  (Postgres may still be starting)
            log.warning("db not ready (%s), retry %d", e, attempt)
            await asyncio.sleep(2)
    raise RuntimeError("oce-svc: database not reachable; run `make infra-up oce-db oce-migrate`")


@asynccontextmanager
async def lifespan(_: FastAPI):
    agentic = not non_agentic()
    loops: list[asyncio.Task] = []
    if agentic:
        await _seed()
        await scheduler.start()
        if occ.client().configured:
            await occ_deploy.resume()  # never raises: a row left `deploying` gets its end
            loops = [
                asyncio.create_task(occ_sync.reconcile_loop()),
                asyncio.create_task(occ_agents.idle_loop()),
            ]
    log.info("oce-svc ready (NON_AGENTIC=%s, OCE loops: %d)", not agentic, len(loops))
    yield
    if agentic:
        for t in loops:
            t.cancel()
        await asyncio.gather(*loops, return_exceptions=True)
        await scheduler.stop()
        try:
            await occ_agents.shutdown()  # after the scheduler: runs cut by the stop leave no lease behind
        except Exception as e:  # noqa: BLE001  (Redis down at stop: the leases expire on their own)
            log.warning("ending the OCE background work: %s", type(e).__name__)
        await occ.close()


def create_app() -> FastAPI:
    app = FastAPI(title="DoubleA oce-svc", version="0.2.0", lifespan=lifespan)
    app.include_router(rpc_router)
    app.include_router(mcp.router)
    app.include_router(stream.router)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True, "non_agentic": non_agentic()}

    return app


app = create_app()
