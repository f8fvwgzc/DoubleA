"""Activity log + realtime publish (specs/api.md#realtime).

Writes end with `await events.commit(db, ...)`: one activity_log row (its id is the sync_id),
the commit, then a Redis publish on `ws:<workspace>`. Notifications queued with `queue_note`
go out on `user:<id>` after the same commit.
"""

import json
import logging
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .models import ActivityLog, Notification
from .utils import context_sync
from .utils.jsonable import to_json
from .utils.redis import redis
lazy from .schemas import NotificationOut

log = logging.getLogger("events")


def ws_channel(ws_id: uuid.UUID | str) -> str:
    return f"ws:{ws_id}"


def user_channel(user_id: uuid.UUID | str) -> str:
    return f"user:{user_id}"


def queue_note(db: AsyncSession, n: Notification) -> None:
    db.add(n)
    db.info.setdefault("notes", []).append(n)


async def commit(
    db: AsyncSession,
    p,
    *,
    ws_id: uuid.UUID,
    entity: str,
    entity_id: uuid.UUID,
    action: str,
    changes: dict[str, Any] | None = None,
    data: Any = None,
) -> int:
    row = ActivityLog(
        workspace_id=ws_id,
        actor_user_id=getattr(p, "user_id", None),
        entity_type=entity,
        entity_id=entity_id,
        action=action,
        changes=to_json(changes or {}),
    )
    db.add(row)
    await db.flush()
    notes: list[Notification] = db.info.pop("notes", [])
    await db.commit()
    event = {
        "type": "sync",
        "sync_id": row.id,
        "entity": entity,
        "id": str(entity_id),
        "action": action,
        "changes": row.changes,
        "data": to_json(data) if data is not None else None,
    }
    await _publish(ws_channel(ws_id), event)
    context_sync.push(context_sync.envelope(row.id, ws_id, row.actor_user_id, entity, entity_id, action,
                                            row.changes, event["data"]))  # fmt: skip
    for n in notes:
        await _publish(user_channel(n.user_id), {"type": "notification", "data": _note_json(n)})
    return row.id


def _note_json(n: Notification) -> dict:
    return NotificationOut.model_validate(n).model_dump(mode="json")


async def _publish(channel: str, payload: dict) -> None:
    try:
        await redis().publish(channel, json.dumps(payload))
    except Exception as e:  # noqa: BLE001  (realtime is best effort; the client can /sync)
        log.warning("publish to %s failed: %s", channel, e)
