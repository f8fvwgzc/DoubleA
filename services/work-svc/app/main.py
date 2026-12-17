"""work-svc: the one API the UI talks to (modular monolith).

REST + OpenAPI under /api/v1, SSE /api/v1/stream, WebSocket /api/v1/ws, JSON-RPC /rpc (internal).
Every request passes the token middleware; every route authorizes with Cedar.
"""

import asyncio
import importlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import settings
from .features import NAMES
from .middleware import cedar
from .middleware.providers import enabled_providers
from .middleware.token import TokenMiddleware
from .models import ESTIMATE_SCALES, PRIORITIES, Status
from .schemas import AppConfig
from .utils.storage import storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("work-svc")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if errors := cedar.validate():
        raise RuntimeError(f"Cedar policies do not match the schema: {errors}")
    try:
        await asyncio.to_thread(storage().ensure_bucket)
    except Exception as e:  # noqa: BLE001
        log.warning("minio bucket check failed: %s", e)
    log.info("work-svc ready (NON_AGENTIC=%s)", settings().non_agentic)
    from .features.iterations import sweep_forever

    sweep = asyncio.create_task(sweep_forever())  # iteration cadence and rollover (R84)
    yield
    sweep.cancel()


app = FastAPI(title="DoubleA work-svc", version="0.2.0", lifespan=lifespan)
app.add_middleware(TokenMiddleware)
for name in NAMES:
    app.include_router(importlib.import_module(f".features.{name}", __package__).router)


@app.get("/healthz", tags=["system"])
async def healthz() -> dict:
    return {"ok": True}


@app.get("/api/v1/config", tags=["system"])
async def app_config() -> AppConfig:
    """Public. The UI reads `non_agentic` to show or hide every agentic button and the chat sidebar."""
    return AppConfig(
        non_agentic=settings().non_agentic,
        auth_providers=enabled_providers(),
        statuses=[s.value for s in Status],
        priorities=PRIORITIES,
        estimate_scales={k.value: v for k, v in ESTIMATE_SCALES.items()},
    )
