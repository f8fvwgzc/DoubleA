"""Push committed changes to context-svc (R27): async, batched, never blocks or fails a request.

`events.commit` hands every event here after Postgres commits. A worker batches up to 200 events
or 200 ms and calls `graph.ingest`. If context-svc is down the batch is dropped after retries:
context-svc catches up from `sync.events` (activity_log) on its own, so nothing is lost for good.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from ..config import settings
from .jsonable import to_json
lazy from .clients import context

log = logging.getLogger("context-sync")
BATCH, WINDOW, LIMIT = 200, 0.2, 10_000
_state: dict[str, Any] = {"queue": None, "task": None}


def envelope(sync_id: int, ws_id, actor, entity: str, entity_id, action: str, changes: dict | None,
             data: Any) -> dict:  # fmt: skip
    return {"sync_id": sync_id, "ws": str(ws_id), "actor": str(actor) if actor else None,
            "at": datetime.now(UTC).isoformat(), "entity": entity, "id": str(entity_id), "action": action,
            "changes": to_json(changes or {}), "data": to_json(data) if data is not None else None}  # fmt: skip


def push(ev: dict) -> None:
    if not settings().context_sync:
        return
    q: asyncio.Queue | None = _state["queue"]
    if q is None:
        q = _state["queue"] = asyncio.Queue()
    if _state["task"] is None or _state["task"].done():
        _state["task"] = asyncio.create_task(_worker(q), name="context-sync")
    if q.qsize() >= LIMIT:
        q.get_nowait()  # oldest goes; catch-up brings it back
    q.put_nowait(ev)


def upsert(ws_id: uuid.UUID, p, entity: str, items: list) -> None:
    """Rows written without their own activity row (bulk agent tasks): the graph still gets them."""
    for it in items:
        push(envelope(0, ws_id, getattr(p, "user_id", None), entity, it.id, "upsert", None, it))


async def _worker(q: asyncio.Queue) -> None:
    while True:
        batch = [await q.get()]
        deadline = asyncio.get_running_loop().time() + WINDOW
        while len(batch) < BATCH:
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                break
            try:
                batch.append(await asyncio.wait_for(q.get(), left))
            except TimeoutError:
                break
        for attempt in range(3):
            try:
                res = await context().call("graph.ingest", {"events": batch})
                if res and res.get("errors"):
                    log.warning("context-svc refused %d events: %s", len(res["errors"]), res["errors"][:3])
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    log.warning("context-svc unreachable, %d events left to catch-up: %s", len(batch), e)
                await asyncio.sleep(0.5 * 2**attempt)
