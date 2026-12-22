"""oce-svc: the agent runtime adapter (specs/oce-svc.md, docs/).

Chat, propose and plan runs go to OpenClaw Enterprise (R88: utils/occ*.py, runners/oce.py); Codex app-server
runs code in a per-run sandbox container. oce-svc owns the agent registry, prompt assembly, the run scheduler, live
run control and the event stream. work-svc calls it with JSON-RPC on /rpc and SSE on /v1/runs/{id}/events, Codex
calls /mcp, and every other service uses the control API on /v1 (R91: app/control/, docs/OCE-API.md).

With OCC configured, two loops keep OpenClaw Enterprise in line with the agents and the OpenAI settings (R90):
reconcile (utils/occ_sync.py) and idle stop (utils/occ_agents.py). At start, deploys that a process before this one
left under way are followed again (utils/occ_deploy.py). At stop, this process's leases on OCE Agents end.

NON_AGENTIC=TRUE → every route refuses (403 / JSON-RPC -32003); no worker and no OCE loop starts (R39).
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from doublea_common import non_agentic
from fastapi import FastAPI, Response

from . import scheduler  # importing .features registers their RPC methods
from .control import bootstrap, oce, timer
from .control import router as control
from .features import delivery, mcp, model_proxy, model_sync, proposals, registry, runs, stream, task_engine  # noqa: F401  # fmt: skip
from .features.rpc import router as rpc_router
from .utils import occ, occ_agents, occ_deploy, occ_sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(
    logging.WARNING
)  # it logs whole URLs: a Slack or Google Chat webhook is a secret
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
        if control.on():  # R91, R92: these belong to the control API
            parts = (task_engine, bootstrap, timer, delivery)
            loops += [asyncio.create_task(part.loop()) for part in parts]
    log.info("oce-svc ready (NON_AGENTIC=%s, background loops: %d)", not agentic, len(loops))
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
    app.include_router(model_proxy.router)
    app.include_router(stream.router)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True, "non_agentic": non_agentic()}

    @app.get("/readyz")
    async def readyz(response: Response) -> dict:
        """Ready to take work: Postgres (with the tables) and Redis answer. OpenClaw Enterprise may be down."""
        found = await oce.parts(own=True)
        response.status_code = 200 if all(v == "ok" for v in found.values()) else 503
        return {"ok": response.status_code == 200, "parts": found}

    app.mount("/v1", control.create())  # after the stream router: /v1/runs/{id}/events is work-svc's
    return app


app = create_app()
