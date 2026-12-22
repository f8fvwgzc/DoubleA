"""Channels and deliveries (R92, docs/OCE-API.md#channels): where agents reach people without being asked, and what
became of each message. A channel is a row of `oce.resources`; features/delivery.py sends."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from ..config import settings
from ..db import Session
from ..features import delivery, notices
from ..models import Delivery, Resource, Schedule, Space
from ..utils import audit, crypto, egress, spaces
from .auth import In, within
from .catalog import put_resource, resource_out
from .errors import ApiError, conflict, invalid, not_found
from .schemas import Key
from .schemas_proactive import ChannelIn

router = APIRouter(prefix="/namespaces/{namespace}", tags=["channels"])
read, run, configure = within("read"), within("run"), within("configure")
HOOKS = {"slack": ("hooks.slack.com", "hooks.slack-gov.com"), "google_chat": ("chat.googleapis.com",)}


def out(r: Resource) -> dict:
    shown = resource_out(r)
    del shown["address"]
    return shown


async def _address(body: ChannelIn, secret: str | None) -> str | None:
    """Where the messages and the secret go. None: a Slack or Google Chat channel that keeps its stored secret."""
    if body.kind == "webhook":
        await egress.check(body.url)
        return body.url
    if not secret:
        return None
    if "://" not in secret:
        return settings().slack_api_url
    host = egress.parse(secret)[1]
    if host not in HOOKS[body.kind] and not egress.allowed_host(host):
        raise invalid(
            f"secret: a webhook URL of kind '{body.kind}' starts with https://{HOOKS[body.kind][0]}/"
        )
    return "https://" + host  # the rest of the URL is the secret


async def put(space: Space, key: str, body: ChannelIn, actor: str) -> Resource:
    secret = body.secret.get_secret_value().strip() if body.secret else None
    old = await spaces.resource(space.id, "channel", key)
    if not secret and (old is None or not old.secret or old.spec["kind"] != body.kind):
        raise invalid("a new channel, or one of another kind, needs the field secret")
    spec = body.model_dump(mode="json", exclude={"secret"})
    spec["address"] = await _address(body, secret) or old.spec["address"]
    if body.kind == "slack" and not secret and not body.to and "://" not in crypto.reveal(old.secret):
        raise invalid("to: a bot token needs the channel to write to")
    return await put_resource(space, "channel", key, spec, secret, ("address",), actor)


async def _get(space: Space, key: str) -> Resource:
    if (r := await spaces.resource(space.id, "channel", key)) is None:
        raise not_found(f"channel '{key}'")
    return r


@router.get("/channels", summary="List channels")
async def list_channels(at: In = Depends(read)) -> dict:
    return {"items": [out(r) for r in await spaces.resources(at.space.id, "channel")]}


@router.get("/channels/{channel}", summary="One channel")
async def get_channel(channel: str, at: In = Depends(read)) -> dict:
    return out(await _get(at.space, channel))


@router.put("/channels/{channel}", summary="Connect Slack, Google Chat or a webhook, or replace it")
async def save_channel(channel: Key, body: ChannelIn, at: In = Depends(configure)) -> dict:
    return out(await put(at.space, channel, body, at.who.name))


@router.delete("/channels/{channel}", status_code=204, summary="Remove a channel")
async def delete_channel(channel: str, at: In = Depends(configure)) -> None:
    r = await _get(at.space, channel)
    async with Session() as db:
        q = select(Schedule.key).where(
            Schedule.space_id == at.space.id, Schedule.channels.contains([channel])
        )
        if used := list((await db.scalars(q.order_by(Schedule.key))).all()):
            raise conflict(
                f"channel '{channel}' is used by schedules: {', '.join(used)}", {"schedules": used}
            )
        await db.delete(r)
        await db.commit()
    await audit.record(at.space.id, at.who.name, "channel.delete", channel)


@router.post("/channels/{channel}/test", summary="Send a test message now")
async def test_channel(channel: str, at: In = Depends(configure)) -> dict:
    """200 when the channel took it; 502 `channel_failed` with the reason when it did not."""
    r = await _get(at.space, channel)
    event = {"id": str(uuid.uuid7()), "type": "test", "at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
             "namespace": at.space.key, "data": {}}  # fmt: skip
    try:
        await delivery.send(r.spec, secret := crypto.reveal(r.secret), event)
    except delivery.NotSent as e:
        raise ApiError(502, "channel_failed", str(e).replace(secret, "…")) from None
    return {"ok": True}


# ---- what became of the messages ----
def delivery_out(d: Delivery) -> dict:
    return {"id": str(d.id), "channel": d.channel, "type": d.type, "status": d.status, "attempts": d.attempts,
            "error": d.error, "data": d.data, "created_at": d.created_at, "sent_at": d.sent_at,
            "next_attempt_at": d.next_at if d.status == "pending" else None}  # fmt: skip


@router.get("/deliveries", summary="List messages to channels, newest first")
async def list_deliveries(at: In = Depends(read), status: Literal["pending", "sent", "failed"] | None = None,
                          channel: str | None = None, limit: int = Query(default=50, ge=1, le=200),
                          offset: int = Query(default=0, ge=0)) -> dict:  # fmt: skip
    q = (
        select(Delivery)
        .where(Delivery.space_id == at.space.id)
        .order_by(Delivery.created_at.desc(), Delivery.id)
    )
    if status:
        q = q.where(Delivery.status == status)
    if channel:
        q = q.where(Delivery.channel == channel)
    async with Session() as db:
        return {"items": [delivery_out(d) for d in await db.scalars(q.limit(limit).offset(offset))]}


@router.post("/deliveries/{delivery_id}/retry", summary="Send a failed message again")
async def retry_delivery(delivery_id: uuid.UUID, at: In = Depends(run)) -> dict:
    async with Session() as db:
        d = await db.get(Delivery, delivery_id, with_for_update=True)
        if d is None or d.space_id != at.space.id:
            raise not_found("delivery")
        if d.status != "failed":
            raise conflict(f"the delivery is {d.status}")
        now = datetime.now(UTC)
        d.status, d.attempts, d.next_at, d.created_at = "pending", 0, now, now  # it has a day again
        await db.commit()
        shown = delivery_out(d)
    notices.wake()
    await audit.record(at.space.id, at.who.name, "delivery.retry", str(delivery_id))
    return shown
