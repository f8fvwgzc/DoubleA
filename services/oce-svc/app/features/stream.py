"""Live run events over SSE (R55). work-svc relays this to the browser after its Cedar check.

`GET /v1/runs/{id}/events?since=<seq>` (or `Last-Event-ID`) replays every event after that seq, then follows the
Redis stream live. Each frame carries `id: <seq>`, so a dropped connection resumes with no gap and no duplicate.
A `: ping` comment goes out every 15 s; the stream ends after `run.finished`. Above OCE_MAX_STREAMS open streams of
this instance (the control API's included) a new one is refused: 429.
"""

import json
import uuid
from collections.abc import Callable

from doublea_common import non_agentic
from doublea_common.jsonrpc import RpcError
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..db import Session
from ..models import Run
from ..utils import events, spaces
from .rpc import guard

router = APIRouter()
HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}


def sse(ev: dict) -> str:
    return f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {json.dumps(ev['data'], default=str)}\n\n"


def start_seq(since: int | None, last_event_id: str | None) -> int:
    if last_event_id and last_event_id.strip().isdigit():
        return int(last_event_id)
    return max(since or 0, 0)


class EventStream(StreamingResponse):
    """The events of a run or a task group after `since` (or Last-Event-ID), then live ones, until the last.
    `shape` changes each before it is sent. events.TooManyStreams when there is no place for it."""

    def __init__(
        self, source: uuid.UUID, request: Request, since: int | None, shape: Callable[[dict], dict] = dict
    ):
        after = start_seq(since, request.headers.get("last-event-id"))
        events.enter()  # given back by __call__, which runs also when the client is gone already
        super().__init__(
            self.frames(source, request, after, shape), media_type="text/event-stream", headers=HEADERS
        )

    @staticmethod
    async def frames(source: uuid.UUID, request: Request, after: int, shape: Callable[[dict], dict] = dict):
        yield "retry: 2000\n\n"
        async for ev in events.follow(source, after):
            if await request.is_disconnected():
                return
            yield ": ping\n\n" if ev is None else sse(shape(ev))

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            events.leave()


@router.get("/v1/runs/{run_id}/events")
async def run_events(run_id: uuid.UUID, request: Request, since: int | None = None) -> StreamingResponse:
    if non_agentic():
        raise HTTPException(403, "agentic features are disabled (NON_AGENTIC=TRUE)")
    try:
        await guard(request)
    except RpcError as e:
        raise HTTPException(403, e.message) from e
    async with Session() as db:
        run = await db.get(Run, run_id)
    # a control namespace's run (R91) is read through /v1/namespaces/{namespace}/runs/{id}/events, with its key
    if run is None or await spaces.get(run.workspace_id) is not None:
        raise HTTPException(404, "run not found")
    try:
        return EventStream(run_id, request, since)
    except events.TooManyStreams as e:
        raise HTTPException(429, str(e)) from e
