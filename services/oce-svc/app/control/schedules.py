"""Schedules (R92, docs/OCE-API.md#schedules): an agent works at set times without being asked, and its answer goes to
channels. control/timer.py runs them. OpenClaw Enterprise has automations of its own, but no service key may make one,
and their results are sent nowhere."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from ..db import Session
from ..models import Resource, Schedule, Space
from ..utils import audit, cron, spaces
from . import agents, timer
from .auth import In, within
from .errors import ApiError, conflict, invalid, not_found
from .schemas import Key
from .schemas_proactive import ScheduleControl, ScheduleIn

router = APIRouter(prefix="/namespaces/{namespace}/schedules", tags=["schedules"])
read, run, configure = within("read"), within("run"), within("configure")
MOST = 200  # schedules of one namespace
TIMES = ("cron", "timezone", "every_s", "at")


def out(s: Schedule) -> dict:
    return {
        "key": s.key, "agent": s.agent, "message": s.message, "cron": s.cron, "timezone": s.timezone, "every_s": s.every_s,
        "at": s.at, "channels": s.channels, "send": s.send, "remember": s.remember, "enabled": s.enabled,
        "user": s.on_behalf_of, "metadata": s.metadata_, "client": s.created_by, "conversation": timer.conversation(s),
        "next_at": s.next_at if s.enabled else None, "running": str(s.open_run) if s.open_run else None,
        "last": {"run_id": str(s.last_run) if s.last_run else None, "at": s.last_at, "status": s.last_status,
                 "error": s.last_error},
        "failures": s.failures, "created_at": s.created_at, "updated_at": s.updated_at,
    }  # fmt: skip


async def _find(db, space: Space, key: str, lock: bool = False) -> Schedule:
    q = select(Schedule).where(Schedule.space_id == space.id, Schedule.key == key)
    if (s := await db.scalar(q.with_for_update() if lock else q)) is None:
        raise not_found(f"schedule '{key}'")
    return s


async def check(space: Space, body: ScheduleIn) -> None:
    await agents.find(space, body.agent)
    async with Session() as db:
        q = select(Resource.key).where(Resource.space_id == space.id, Resource.kind == "channel")
        have = set((await db.scalars(q)).all())
    if missing := [c for c in body.channels if c not in have]:
        raise invalid(f"unknown channels: {', '.join(missing)}", {"channels": missing})


def plan(s: Schedule, now: datetime) -> None:
    """From now on: what was missed before does not count."""
    if s.at and s.at <= now:
        raise invalid("at: this time is over")
    s.next_at = cron.following(cron=s.cron, timezone=s.timezone, every_s=s.every_s, at=s.at, now=now)
    s.try_at = s.next_at


@spaces.upsert
async def put(space: Space, key: str, body: ScheduleIn, actor: str) -> Schedule:
    await check(space, body)
    now = datetime.now(UTC)
    values = body.model_dump(exclude={"user", "metadata"}) | {
        "on_behalf_of": body.user, "metadata_": body.metadata, "channels": list(dict.fromkeys(body.channels))}  # fmt: skip
    async with Session() as db:
        q = select(Schedule).where(Schedule.space_id == space.id, Schedule.key == key)
        s = await db.scalar(q.with_for_update())
        if s is None:
            n = await db.scalar(
                select(func.count()).select_from(Schedule).where(Schedule.space_id == space.id)
            )
            if n >= MOST:
                raise ApiError(422, "too_many_schedules", f"a namespace holds at most {MOST} schedules", {"limit": MOST})  # fmt: skip
            s = Schedule(space_id=space.id, key=key, enabled=False, failures=0)
            db.add(s)
        again = not s.enabled or any(getattr(s, f) != values[f] for f in TIMES)
        for f, v in values.items():
            setattr(s, f, v)
        s.created_by = actor
        if again:
            plan(s, now)
        await db.commit()
        await db.refresh(s)
    timer.wake()
    detail = {
        "agent": body.agent,
        "channels": body.channels,
        **{f: str(v) for f in TIMES if (v := values[f])},
    }
    await audit.record(space.id, actor, "schedule.put", key, detail=detail)
    return s


@router.get("", summary="List schedules")
async def list_schedules(at: In = Depends(read)) -> dict:
    async with Session() as db:
        q = select(Schedule).where(Schedule.space_id == at.space.id).order_by(Schedule.key)
        return {"items": [out(s) for s in await db.scalars(q)]}


@router.get("/{schedule}", summary="One schedule: when it runs next, and how it went last time")
async def get_schedule(schedule: str, at: In = Depends(read)) -> dict:
    async with Session() as db:
        return out(await _find(db, at.space, schedule))


@router.put("/{schedule}", summary="Create or replace a schedule; needs the scope run too")
async def save_schedule(schedule: Key, body: ScheduleIn, at: In = Depends(configure)) -> dict:
    """It asks the agent in the name of the client that saved it last, so that client must be allowed to ask."""
    if not at.who.may("run"):
        raise ApiError(
            403, "forbidden", "this API key does not have the scope 'run': a schedule asks an agent"
        )
    return out(await put(at.space, schedule, body, at.who.name))


@router.delete(
    "/{schedule}", status_code=204, summary="Delete a schedule; a run that goes on is not sent any more"
)
async def delete_schedule(schedule: str, at: In = Depends(configure)) -> None:
    async with Session() as db:
        await db.delete(await _find(db, at.space, schedule, lock=True))
        await db.commit()
    await audit.record(at.space.id, at.who.name, "schedule.delete", schedule)


@router.post("/{schedule}/control", summary="Pause or resume a schedule, or run it now")
async def control_schedule(schedule: str, body: ScheduleControl, at: In = Depends(run)) -> dict:
    """run_now asks the agent at once, also while the schedule is paused, and changes none of its times."""
    async with Session() as db:
        s = await _find(db, at.space, schedule, lock=True)
        if body.action == "run_now":
            if s.open_run:
                raise conflict("its last run is still going", {"run_id": str(s.open_run)})
            await timer.ask(at.space, s)
        elif s.enabled != (body.action == "resume"):
            s.enabled = body.action == "resume"
            if s.enabled:
                plan(s, datetime.now(UTC))
        await db.commit()
        await db.refresh(s)
        shown = out(s)
    timer.wake()
    await audit.record(at.space.id, at.who.name, f"schedule.{body.action}", schedule)
    return shown
