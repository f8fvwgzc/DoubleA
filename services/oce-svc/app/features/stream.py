"""Live run events over SSE (R55). work-svc relays this to the browser after its Cedar check.

`GET /v1/runs/{id}/events?since=<seq>` (or `Last-Event-ID`) replays every event after that seq, then follows the
Redis stream live. Each frame carries `id: <seq>`, so a dropped connection resumes with no gap and no duplicate.
A `: ping` comment goes out every 15 s; the stream ends after `run.finished`.
"""

import json
import uuid

from doublea_common import non_agentic
from doublea_common.jsonrpc import RpcError, service_guard
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..db import Session
from ..models import Run
from ..utils.events import follow

router = APIRouter()
HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


def sse(ev: dict) -> str:
    return f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {json.dumps(ev['data'], default=str)}\n\n"


def start_seq(since: int | None, last_event_id: str | None) -> int:
    if last_event_id and last_event_id.strip().isdigit():
        return int(last_event_id)
    return max(since or 0, 0)


@router.get("/v1/runs/{run_id}/events")
async def run_events(run_id: uuid.UUID, request: Request, since: int | None = None) -> StreamingResponse:
    if non_agentic():
        raise HTTPException(403, "agentic features are disabled (NON_AGENTIC=TRUE)")
    try:
        await service_guard(request)
    except RpcError as e:
        raise HTTPException(403, e.message) from e
    async with Session() as db:
        if await db.get(Run, run_id) is None:
            raise HTTPException(404, "run not found")
    after = start_seq(since, request.headers.get("last-event-id"))

    async def gen():
        yield "retry: 2000\n\n"
        async for ev in follow(run_id, after):
            if await request.is_disconnected():
                return
            yield ": ping\n\n" if ev is None else sse(ev)

    return StreamingResponse(gen(), media_type="text/event-stream", headers=HEADERS)
