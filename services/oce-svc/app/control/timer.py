"""Runs the schedules (R92, docs/OCE-API.md#schedules).

Safe with several instances and at any crash: a schedule is worked on under its row lock, the id of its run follows
from the schedule and the time it was due, and its answer is stored for the channels in the same transaction that
closes the run. So no time runs twice, and no answer gets lost or is stored twice.

- A run that still goes on when the next time comes: that time is left out.
- Times missed while oce-svc was down: one run for all of them.
- A start that cannot be now (no OpenAI key, a full queue, no answer from the authz-svc) is tried again. So is a run that
  ended before its agent got anything (no free slot, OpenClaw Enterprise away), for an hour.
"""

import asyncio
import contextlib
import logging
import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select

from ..config import settings
from ..db import Session
from ..features import notices
from ..models import ACTIVE, Run, Schedule, Space
from ..utils import cron
from . import runs
from .auth import Caller
from .errors import ApiError, convert
from .schemas import AskIn

log = logging.getLogger("oce.timer")
LATER_S, GIVE_UP = 60, timedelta(hours=1)
NOTHING = "NOTHING_TO_REPORT"
# Starts wait for authz-svcs: a slow one of one namespace holds up only that namespace. Few: each holds connections
AT_ONCE, EACH = 4, 2
_wake = asyncio.Event()
_busy: dict[uuid.UUID, tuple[uuid.UUID, asyncio.Task]] = {}  # schedule → its namespace and its step
_rest: dict[uuid.UUID, float] = {}  # schedule → not before; only here: another instance may try once more


def wake() -> None:
    _wake.set()


def conversation(s: Schedule, due: datetime | None = None) -> str | None:
    """What the client that made the schedule can go on with: `ask` with it and the same `user` is an answer to the
    agent. None: each run has its own (it is in the message)."""
    if s.remember:
        return f"schedule:{s.key}"
    return f"schedule:{s.key}:{due.astimezone(UTC):%Y%m%dT%H%M%S}" if due else None


def question(s: Schedule, now: datetime) -> str:
    """The message, and what the agent cannot know: that nobody asks right now, and when to be silent."""
    where = "goes to people as a message" if s.channels else "is stored"
    lines = [f"(This is the schedule '{s.key}'. It is {now.astimezone(ZoneInfo(s.timezone)):%A, %d %B %Y, %H:%M} "
             f"({s.timezone}). Nobody can answer you now. Your whole answer {where}: write it for someone who has not "
             "seen this request."]  # fmt: skip
    if s.send == "when_needed":
        lines.append(f"If there is nothing that they must know, answer only with {NOTHING}.")
    return f"{s.message}\n\n{' '.join(lines)})"


async def ask(space: Space, s: Schedule, due: datetime | None = None, instead: Run | None = None) -> None:
    """Start its run. Raises what `/ask` would answer. The caller holds the row lock and commits. `instead`: of this run,
    whose agent got nothing."""
    now = datetime.now(UTC)
    run_id = uuid.uuid5(s.id, due.isoformat()) if due else uuid.uuid4()
    if instead:
        run_id = uuid.uuid5(instead.id, "again")
    async with Session() as db:
        there = await db.get(Run, run_id) is not None  # the start was cut off before its commit
    if not there:
        talk = instead.trigger["conversation"] if instead else conversation(s, due or now)
        body = AskIn(message=question(s, now), conversation=talk, user=s.on_behalf_of,
                     metadata=s.metadata_)  # fmt: skip
        who = Caller(s.created_by, frozenset({"run"}))
        await runs.start(space, s.agent, body, who, schedule=(s.key, run_id))
    s.open_run = s.last_run = run_id
    s.last_status, s.last_error = "running", None
    if not instead:
        s.last_at = now


async def failed(db, s: Schedule, why: str | None) -> None:
    """Its people are told at the first failure in a row, not at each one."""
    s.last_status, s.last_error, s.failures = "failed", why, s.failures + 1
    if s.failures == 1:
        await notices.add(db, s.space_id, "schedule.failed", {
            "schedule": s.key, "agent": s.agent, "error": why, "run_id": str(s.last_run) if s.last_run else None,
            "user": s.on_behalf_of, "metadata": s.metadata_}, s.channels)  # fmt: skip


def told(s: Schedule, output: str) -> str | None:
    """What people get of an answer; None: nothing."""
    text = output.strip()
    if s.send == "when_needed" and NOTHING in text:
        text = text.replace(NOTHING, "").strip()
        if not re.search(r"\w", text):
            return None
    return text or None


async def again(space: Space, s: Schedule, run: Run) -> bool:
    """The run ended before its agent got anything. True: that is tried again, now or soon."""
    now = datetime.now(UTC)
    if not (s.enabled and (run.result or {}).get("refused")) or now > s.last_at + GIVE_UP:
        return False
    s.last_error = run.error
    wait_s = LATER_S - (now - run.finished_at).total_seconds()
    if wait_s <= 0:
        try:
            await ask(space, s, instead=run)
            return True
        except Exception as e:  # noqa: BLE001
            if not later(convert(e)):
                return False
            wait_s = LATER_S
    _rest[s.id] = time.monotonic() + wait_s
    return True


async def close(db, space: Space, s: Schedule) -> None:
    """Its run has ended: the answer goes to the channels."""
    run = await db.get(Run, s.open_run)
    if run is not None and (run.status in ACTIVE or await again(space, s, run)):
        return
    s.open_run = None
    if run is None or run.status == "failed":
        await failed(db, s, run.error if run else "its run is gone")
        return
    s.last_status, s.last_error, s.failures = run.status, run.error, 0
    if run.status == "succeeded" and (text := told(s, run.output or "")):
        about = notices.about(run.trigger)
        await notices.add(db, s.space_id, "message", {
            "agent": s.agent, "name": s.key, "text": text[: notices.MAX_TEXT], "run_id": str(run.id), **about},
            s.channels)  # fmt: skip


def later(e: ApiError) -> bool:
    """The start may work soon."""
    if e.code in ("denied_by_authz", "approval_required"):
        return not (e.details or {}).get("answered", True)
    return e.status in (429, 500, 502, 503) or e.code == "openai_not_configured"


async def fire(db, space: Space, s: Schedule, now: datetime) -> None:
    due = s.next_at
    if s.open_run:
        if s.at:  # its only time: wait for the run that somebody started by hand
            s.try_at = now + timedelta(seconds=LATER_S)
            return
        log.info("schedule %s/%s: its last run still goes on, so %s is left out", space.key, s.key, due)
    else:
        try:
            await ask(space, s, due)
        except Exception as e:  # noqa: BLE001
            err = convert(e)
            if later(err):
                s.last_error, s.try_at = err.message, now + timedelta(seconds=LATER_S)
                return
            await failed(db, s, err.message)
    s.next_at = s.try_at = cron.following(
        cron=s.cron, timezone=s.timezone, every_s=s.every_s, at=s.at, now=now, last=due
    )


async def step(schedule_id: uuid.UUID) -> bool:
    """True: it did something."""
    async with Session() as db:
        s = await db.get(Schedule, schedule_id, with_for_update={"skip_locked": True})
        if s is None:  # another instance is at it, or it was deleted
            return False
        space = await db.get(Space, s.space_id)
        if space.status != "active":
            return False
        now = datetime.now(UTC)
        if s.open_run:
            await close(db, space, s)
        if s.enabled and s.try_at and s.try_at <= now:
            await fire(db, space, s, now)
        await db.commit()
    notices.wake()
    return schedule_id not in _rest


async def tick() -> None:
    now = datetime.now(UTC)
    ended = select(Run.id).where(Run.id == Schedule.open_run, Run.status.in_(ACTIVE)).exists()
    for i in [i for i, t in _rest.items() if t < time.monotonic()]:
        del _rest[i]
    each = Counter(space_id for space_id, _ in _busy.values())
    full = [space_id for space_id, n in each.items() if n >= EACH]
    q = select(Schedule.id, Schedule.space_id).where(
        or_(Schedule.enabled & (Schedule.try_at <= now), Schedule.open_run.is_not(None) & ~ended),
        Schedule.id.not_in([*_busy, *_rest]), Schedule.space_id.not_in(full))  # fmt: skip
    place = func.row_number().over(partition_by=Schedule.space_id, order_by=Schedule.try_at)
    first = q.add_columns(Schedule.try_at, place.label("place")).subquery()
    async with Session() as db:
        q = select(first.c.id, first.c.space_id).where(first.c.place <= EACH).order_by(first.c.try_at)
        todo = (await db.execute(q)).all()
    for schedule_id, space_id in todo:
        if len(_busy) >= AT_ONCE:
            return
        if each[space_id] < EACH:
            each[space_id] += 1
            _busy[schedule_id] = (space_id, asyncio.create_task(_work(schedule_id)))


async def _work(schedule_id: uuid.UUID) -> None:
    try:
        done = await step(schedule_id)
    except Exception as e:  # noqa: BLE001  (one schedule's trouble is not the others')
        log.warning("schedule %s: %s", schedule_id, type(e).__name__)
        done = False
    finally:
        del _busy[schedule_id]
    if done:
        wake()  # the next one may be due already


async def loop() -> None:
    try:
        await _loop()
    finally:
        for _, task in list(_busy.values()):
            task.cancel()


async def _loop() -> None:
    while True:
        _wake.clear()
        try:
            await tick()
        except Exception as e:  # noqa: BLE001  (Postgres is away: the next tick tries again)
            log.warning("schedules: %s", type(e).__name__)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(_wake.wait(), settings().oce_task_tick_s)
