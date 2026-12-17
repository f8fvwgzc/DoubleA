"""Realtime: SSE stream, WebSocket, and /sync catch-up (specs/api.md#realtime).

Both transports send the same frames: {"type":"sync",...} for activity, {"type":"notification",...}
for the caller's inbox, {"type":"reset"} when the client is too far behind.
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import SessionLocal, get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..middleware.token import authenticate
from ..models import ActivityLog
from ..schemas import SyncEvent, SyncPage
from ..utils.redis import redis

router = APIRouter(prefix="/api/v1", tags=["realtime"])
MAX_GAP = 1000
HEARTBEAT = 15


async def catch_up(db: AsyncSession, ws_id: uuid.UUID, since: int) -> SyncPage:
    """Events after `since`. since < 0 means "from now" (a new client that just loaded everything)."""
    if since < 0:
        last = await db.scalar(
            select(ActivityLog.id).where(ActivityLog.workspace_id == ws_id).order_by(ActivityLog.id.desc())
        )
        return SyncPage(events=[], last_sync_id=last or 0)
    q = select(ActivityLog).where(ActivityLog.workspace_id == ws_id, ActivityLog.id > since)
    rows = list((await db.execute(q.order_by(ActivityLog.id).limit(MAX_GAP + 1))).scalars())
    if len(rows) > MAX_GAP:
        last = await db.scalar(
            select(ActivityLog.id).where(ActivityLog.workspace_id == ws_id).order_by(ActivityLog.id.desc())
        )
        return SyncPage(events=[], last_sync_id=last or since, reset=True)
    evs = [
        SyncEvent(
            sync_id=r.id, entity=r.entity_type, id=r.entity_id, action=r.action, changes=r.changes or {}
        )
        for r in rows
    ]
    return SyncPage(events=evs, last_sync_id=rows[-1].id if rows else since)


@router.get("/workspaces/{ws_id}/sync")
async def sync(
    ws_id: uuid.UUID, since: int = 0, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SyncPage:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    return await catch_up(db, ws_id, since)


async def _can_read(p: Principal, ws_id: uuid.UUID) -> None:
    """Cedar `workspace.read` with a short-lived session (a stream must not hold a db connection)."""
    async with SessionLocal() as db:
        await authz.check(db, p, "workspace.read", authz.workspace(ws_id))


async def frames(p: Principal, ws_id: uuid.UUID, since: int) -> AsyncIterator[dict]:
    """Subscribe first, then catch up, then live events (deduplicated by sync_id)."""
    pubsub = redis().pubsub()
    await pubsub.subscribe(events.ws_channel(ws_id), events.user_channel(p.user_id))
    try:
        async with SessionLocal() as db:
            page = await catch_up(db, ws_id, since)
        if page.reset:
            yield {"type": "reset", "sync_id": page.last_sync_id}
        for ev in page.events:
            yield ev.model_dump(mode="json")
        # Caught up: the client goes "Live" and remembers where to resume. Also flushes headers at once.
        yield {"type": "ready", "sync_id": page.last_sync_id}
        last, quiet_since = page.last_sync_id, time.monotonic()
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=HEARTBEAT)
            if msg is None:
                if time.monotonic() - quiet_since >= HEARTBEAT:
                    quiet_since = time.monotonic()
                    yield {"type": "ping"}
                continue
            quiet_since = time.monotonic()
            frame = json.loads(msg["data"])
            if frame.get("type") == "sync":
                if frame["sync_id"] <= last:
                    continue
                last = frame["sync_id"]
            yield frame
    finally:
        await pubsub.unsubscribe()
        await pubsub.aclose()


@router.get("/stream")
async def stream(
    request: Request, ws: uuid.UUID, since: int = 0, p: Principal = Depends(current)
) -> StreamingResponse:
    """Server-Sent Events. Use fetch streaming so the Authorization header is sent."""
    await _can_read(p, ws)

    async def body():
        async for f in frames(p, ws, since):
            if await request.is_disconnected():
                break
            yield f"event: {f['type']}\ndata: {json.dumps(f)}\n\n" if f["type"] != "ping" else ": ping\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(body(), media_type="text/event-stream", headers=headers)


@router.websocket("/ws")
async def websocket(sock: WebSocket) -> None:
    """First frame: {"type":"auth","token":"...","ws":"<workspace id>","since":N}."""
    await sock.accept()
    try:
        hello = await asyncio.wait_for(sock.receive_json(), timeout=10)
        p = await authenticate(str(hello.get("token", "")))
        ws_id = uuid.UUID(str(hello.get("ws")))
        await _can_read(p, ws_id)
    except (TimeoutError, HTTPException, ValueError) as e:
        await sock.close(code=4401, reason=str(getattr(e, "detail", e))[:120])
        return
    try:
        async for f in frames(p, ws_id, int(hello.get("since") or 0)):
            await sock.send_json(f)
    except WebSocketDisconnect:
        pass
