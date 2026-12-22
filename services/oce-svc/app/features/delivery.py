"""Sends the messages of `oce.deliveries` to their channels (R92, docs/OCE-API.md#channels).

At least once: a delivery is claimed for LEASE_S and marked after its channel took it, so one that was cut off in
between goes out again, with the same id. Each channel gets its messages one after the other. After a failure that may
pass, all that wait for the channel rest, for a day at most, and those that failed least go first, so one that never works
holds up no other; what can never work (a wrong token, no such channel) is `failed` at once.
"""

import asyncio
import hashlib
import hmac
import itertools
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import delete, func, or_, select, update

from ..config import settings
from ..db import Session
from ..models import Delivery, Resource, Space
from ..utils import crypto, egress
from ..utils.redact import Redactor
from . import notices

log = logging.getLogger("oce.delivery")
LEASE_S, SEND_S = 300, 10
EACH, MOST_AT_ONCE = 5, 50  # EACH: of one channel, so that no channel holds up the others
APART_S = 1.0  # Slack and Google Chat take one message a second in a channel
TOO_OLD = timedelta(days=1)
FIRST_PAUSE_S, LONGEST_PAUSE_S = 10, 3600
KEEP_DAYS = 30
CLEAN_EVERY_S = 3600
SLACK_CHARS, GOOGLE_BYTES = 3500, 3900  # a message above 4,000 characters is split, above 4 KB refused
SLACK_LATER = {
    "rate_limited",
    "ratelimited",
    "internal_error",
    "service_unavailable",
    "fatal_error",
    "request_timeout",
}
HOLE = re.compile(r"\{([a-z_]+(?:\.[A-Za-z0-9_-]+)?)\}")


class NotSent(Exception):
    """`later`: it may work the next time, after `pause_s` if the channel said so."""

    def __init__(self, why: str, later: bool = False, pause_s: float | None = None):
        super().__init__(why)
        self.later, self.pause_s = later, pause_s


# ---- the text ----
def link(template: str | None, event: dict) -> str | None:
    """The address in a message, e.g. https://shop.example.com/issues/{metadata.issue}. None when a value is missing."""
    if not template:
        return None
    data = {**event["data"], "namespace": event["namespace"], "type": event["type"]}
    data |= {f"metadata.{k}": v for k, v in (event["data"].get("metadata") or {}).items()}
    found = {name: data.get(name) for name in HOLE.findall(template)}
    if any(v is None or isinstance(v, (dict, list)) for v in found.values()):
        return None
    return HOLE.sub(lambda m: quote(str(found[m.group(1)]), safe=""), template)


def words(event: dict) -> tuple[str, str]:
    """(headline, text) of an event for people."""
    d = event["data"]
    where = f"{d.get('name') or 'task group'}: task {d['task']}" if d.get("task") else (d.get("name") or "")
    match event["type"]:
        case "schedule.failed":
            return f"Schedule {d['schedule']}: {d['agent']} could not do its work", d.get("error") or ""
        case "test":
            return "Test message", "This channel works: agents of this namespace can reach you here."
        case "message":
            return d.get("name") or d.get("agent") or "Agent", d["text"]
        case "approval.needed":
            task = f" (task {d['task']})" if d.get("task") else ""
            return f"{d['agent']}{task} waits for your decision", d["summary"]
        case "task.review_needed":
            return f"{where} waits for your review", d.get("output") or ""
        case "task.finished":
            return f"{where} {_ended(d['status'])}", d.get("error") or ""
        case "group.finished":
            counts = ", ".join(f"{n} {status}" for status, n in sorted((d.get("counts") or {}).items()))
            return f"{where} {_ended(d['status'])}", counts
        case "run.finished":
            return f"{d['agent']} {_ended(d['status'])}", d.get("output") or d.get("error") or ""
    return event["type"], ""


def _ended(status: str) -> str:
    return {"succeeded": "is done", "failed": "failed", "canceled": "was canceled", "skipped": "was skipped"}.get(status, status)  # fmt: skip


def cut(text: str, chars: int, most_bytes: int | None = None) -> str:
    short = text[:chars]
    if most_bytes:
        short = short.encode()[:most_bytes].decode(errors="ignore")
    return text if short == text else short.rstrip() + " …"


def _chat(text: str) -> str:
    """Markdown as Slack and Google Chat write it."""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    return re.sub(r"^#{1,6} +(.+)$", r"*\1*", text, flags=re.M)


def slack_text(event: dict, url: str | None) -> str:
    """An agent's words must never call a whole channel (`<!channel>`) or hide a link: Slack's signs are escaped."""

    def safe(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    head, body = words(event)
    text = f"*{safe(cut(head, 200))}*\n{safe(_chat(cut(body, SLACK_CHARS)))}".strip()
    return text + (f"\n<{safe(url).replace('|', '%7C')}|Open>" if url else "")


def google_text(event: dict, url: str | None) -> str:
    """Google Chat names no way to escape `<users/all>`: the sign itself is replaced."""

    def safe(s: str) -> str:
        return s.replace("<", "‹").replace(">", "›")

    head, body = words(event)
    left = GOOGLE_BYTES - len((url or "").encode()) - 20
    text = cut(f"*{safe(cut(head, 200))}*\n{safe(_chat(body))}".strip(), GOOGLE_BYTES, left)
    return text + (f"\n<{url}|Open>" if url else "")


# ---- the channels ----
def signature(secret: str, timestamp: str, body: str) -> str:
    return "v1=" + hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()


async def _post(url: str, headers: dict | None = None, **what):
    try:
        r = await egress.request("POST", url, headers=headers, timeout_s=SEND_S, **what)
    except egress.EgressError as e:
        raise NotSent(str(e), later=True) from None
    if r.status_code < 300:
        return r
    said = r.headers.get("retry-after", "")
    raise NotSent(f"answered {r.status_code}", later=r.status_code >= 500 or r.status_code in (408, 425, 429),
                  pause_s=min(int(said), LONGEST_PAUSE_S) if said.isascii() and said.isdigit() else None)  # fmt: skip


async def send(spec: dict, secret: str, event: dict) -> None:
    """One message to one channel, or NotSent."""
    url = link(spec.get("link"), event)
    match spec["kind"]:
        case "slack" if "://" in secret:  # an incoming webhook
            await _post(secret, json={"text": slack_text(event, url)})
        case "slack":
            if not spec.get("to"):
                raise NotSent("the channel has no `to`: a bot token needs the channel to write to")
            r = await _post(f"{settings().slack_api_url.rstrip('/')}/chat.postMessage", {"Authorization": f"Bearer {secret}"},
                            json={"channel": spec["to"], "text": slack_text(event, url), "unfurl_links": False, "unfurl_media": False})  # fmt: skip
            _slack_took(r)
        case "google_chat":
            await _post(secret, json={"text": google_text(event, url)})
        case _:
            body = json.dumps({**event, "link": url}, ensure_ascii=False)
            now = str(int(time.time()))
            await _post(spec["url"], {
                "content-type": "application/json", "X-OCE-Delivery": event["id"], "X-OCE-Event": event["type"],
                "X-OCE-Timestamp": now, "X-OCE-Signature": signature(secret, now, body)}, content=body.encode())  # fmt: skip


def _slack_took(r) -> None:
    """Slack says no with status 200."""
    try:
        said = r.json()
        ok, why = said.get("ok") is True, str(said.get("error") or "no reason")
    except ValueError, AttributeError:
        ok, why = False, "an answer that is not Slack's"
    if not ok:
        raise NotSent(f"Slack: {why}", later=why in SLACK_LATER)


# ---- the loop ----
def event_of(d: Delivery, space: Space) -> dict:
    return {"id": str(d.id), "type": d.type, "at": d.created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "namespace": space.key, "data": d.data}  # fmt: skip


async def _claim() -> list[Delivery]:
    now = datetime.now(UTC)
    waits = (Delivery.status == "pending", Delivery.next_at <= now)
    place = func.row_number().over(
        partition_by=(Delivery.space_id, Delivery.channel), order_by=(Delivery.attempts, Delivery.id)
    )
    line = select(Delivery.id, Delivery.next_at, place.label("place")).where(*waits).subquery()
    first = (
        select(line.c.id).where(line.c.place <= EACH).order_by(line.c.next_at, line.c.id).limit(MOST_AT_ONCE)
    )
    due = select(Delivery.id).where(Delivery.id.in_(first), *waits).with_for_update(skip_locked=True)
    async with Session() as db:
        q = update(Delivery).where(Delivery.id.in_(due.scalar_subquery()))
        rows = list(await db.scalars(q.values(next_at=now + timedelta(seconds=LEASE_S)).returning(Delivery)))
        await db.commit()
    return sorted(rows, key=lambda d: (str(d.space_id), d.channel, d.attempts, d.id))


async def _mark(ids: list[uuid.UUID], **values) -> None:
    async with Session() as db:
        await db.execute(update(Delivery).where(Delivery.id.in_(ids)).values(**values))
        await db.commit()


async def _rest(d: Delivery, tries: int, why: str, pause_s: float, claimed: list[uuid.UUID]) -> None:
    """Nothing goes to the channel for a while; the others have lost no attempt."""
    again = datetime.now(UTC) + timedelta(seconds=pause_s)
    waiting = (Delivery.space_id == d.space_id, Delivery.channel == d.channel, Delivery.status == "pending")
    async with Session() as db:
        await db.execute(
            update(Delivery).where(Delivery.id == d.id).values(attempts=tries, error=why, next_at=again)
        )
        await db.execute(update(Delivery).where(*waiting, or_(Delivery.next_at < again, Delivery.id.in_(claimed)))
                         .values(next_at=again))  # fmt: skip
        await db.commit()


async def _one(d: Delivery, space: Space, channel: Resource | None) -> None:
    if channel is None:
        raise NotSent("the channel was deleted")
    if d.created_at < datetime.now(UTC) - TOO_OLD:
        raise NotSent(f"not sent within a day; the last problem: {d.error}")
    try:
        secret = crypto.reveal(channel.secret or "")
    except crypto.SecretsUnavailable as e:
        raise NotSent(str(e), later=True) from None
    try:
        await send(channel.spec, secret, event_of(d, space))
    except NotSent as e:
        raise NotSent(Redactor([secret]).text(str(e)), e.later, e.pause_s) from None


async def _channel(space_id: uuid.UUID, key: str, todo: list[Delivery]) -> None:
    async with Session() as db:
        space, channel = await db.get(Space, space_id), await db.get(Resource, (space_id, "channel", key))
    if space is None:
        return
    for n, d in enumerate(todo):
        if n and channel and channel.spec["kind"] != "webhook":
            await asyncio.sleep(APART_S)
        try:
            await _one(d, space, channel)
            await _mark([d.id], status="sent", sent_at=datetime.now(UTC), attempts=d.attempts + 1, error=None)
        except NotSent as e:
            tries = d.attempts + 1
            log.warning("message %s to %s/%s, attempt %d: %s", d.id, space.key, key, tries, e)
            if not e.later:
                await _mark([d.id], status="failed", attempts=tries, error=str(e))
                continue
            pause = min(FIRST_PAUSE_S * 2 ** min(tries - 1, 20), LONGEST_PAUSE_S)
            await _rest(d, tries, str(e), max(pause, e.pause_s or 0), [x.id for x in todo[n + 1 :]])
            return


async def tick() -> bool:
    """Send what is due. True: there may be more."""
    rows = await _claim()
    by_channel = itertools.groupby(rows, key=lambda d: (d.space_id, d.channel))
    work = [_channel(space_id, key, list(some)) for (space_id, key), some in by_channel]
    for e in await asyncio.gather(*work, return_exceptions=True):
        if isinstance(e, Exception):  # claimed: they come back after LEASE_S
            log.error("sending: %s", type(e).__name__)
    return bool(rows)


async def clean() -> None:
    old = datetime.now(UTC) - timedelta(days=KEEP_DAYS)
    async with Session() as db:
        await db.execute(delete(Delivery).where(Delivery.status != "pending", Delivery.created_at < old))
        await db.commit()


async def loop() -> None:
    cleaned = 0.0
    while True:
        more = False
        try:
            more = await tick()
            if time.monotonic() - cleaned > CLEAN_EVERY_S:
                await clean()
                cleaned = time.monotonic()
        except Exception as e:  # noqa: BLE001  (Postgres is away: the next tick tries again)
            log.warning("deliveries: %s", type(e).__name__)
        if not more:
            await notices.wait(settings().oce_task_tick_s)
