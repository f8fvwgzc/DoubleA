"""Iteration writes shared by the API and the sweep (R84, specs/iterations.md): counts, apply the cadence, close."""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..models import Issue, Iteration, IterationRollover, Status, Team
from ..schemas import IssueOut, IterationOut, IterationSettings, PlannedPeriod
from . import context_sync
from .errors import conflict, invalid
from .iteration_plan import Known, Plan, plan

FINISHED = (Status.done, Status.canceled)


def local_today(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def today(t: Team) -> date:
    """The team's today: its iteration days start at midnight in its time zone."""
    return local_today(t.iteration_tz)


def state_of(r: Iteration, day: date) -> str:
    if r.closed_at is not None:
        return "closed"
    if r.starts_on > day:
        return "planned"
    return "current" if r.ends_on >= day else "awaiting_closure"


def settings_of(t: Team) -> IterationSettings:
    return IterationSettings(auto=t.iteration_auto, weeks=t.iteration_weeks, anchor=t.iteration_anchor,
                             ahead=t.iteration_ahead, rollover=t.iteration_rollover, timezone=t.iteration_tz)  # fmt: skip


async def counts(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, tuple[int, int]]:
    if not ids:
        return {}
    q = (select(Issue.iteration_id, func.count(), func.count().filter(Issue.status == Status.done))
         .where(Issue.iteration_id.in_(ids), Issue.archived_at.is_(None)).group_by(Issue.iteration_id))  # fmt: skip
    return {r[0]: (r[1], r[2]) for r in await db.execute(q)}


async def out(db: AsyncSession, t: Team, rows: list[Iteration]) -> list[IterationOut]:
    c, day = await counts(db, [r.id for r in rows]), today(t)
    res = []
    for r in rows:
        o = IterationOut.model_validate(r)
        o.issue_count, o.done_count = c.get(r.id, (0, 0))
        o.state = state_of(r, day)
        res.append(o)
    return res


async def of_team(db: AsyncSession, team_id: uuid.UUID) -> list[Iteration]:
    q = select(Iteration).where(Iteration.team_id == team_id).order_by(Iteration.starts_on)
    return list((await db.execute(q)).scalars())


async def _plan(db: AsyncSession, t: Team, s: IterationSettings, rows: list[Iteration]) -> Plan:
    c = await counts(db, [r.id for r in rows])
    known = [Known(r.id, r.number, r.starts_on, r.ends_on, r.closed_at is not None, c.get(r.id, (0, 0))[0], r.auto)
             for r in rows]  # fmt: skip
    return plan(s.weeks, s.anchor, s.ahead, known, local_today(s.timezone), t.iteration_seq)


async def preview(db: AsyncSession, t: Team, s: IterationSettings) -> list[PlannedPeriod]:
    """ "Periods after change": what these settings would give, nothing saved."""
    p = await _plan(db, t, s, await of_team(db, t.id))
    return [PlannedPeriod(**vars(x)) for x in p.periods]


def overlaps(
    rows: list[Iteration], starts_on: date, ends_on: date, skip: uuid.UUID | None = None
) -> Iteration | None:
    return next((r for r in rows if r.id != skip and r.starts_on <= ends_on and starts_on <= r.ends_on), None)


async def apply_plan(
    db: AsyncSession, t: Team
) -> tuple[list[PlannedPeriod], list[Iteration], list[uuid.UUID]]:
    """Make the team's iterations match its cadence (team row locked by the caller). Does not commit.
    Returns the plan, the iterations created or re-dated, and the ids deleted."""
    if not t.iteration_auto or t.iteration_anchor is None:
        return [], [], []
    rows = {r.id: r for r in await of_team(db, t.id)}
    p = await _plan(db, t, settings_of(t), list(rows.values()))
    for i in p.delete:  # empty planned iterations (the team row is locked: nothing joined them meanwhile)
        await db.delete(rows[i])
    await db.flush()  # dates move into the freed slots only after the deletes
    touched: list[Iteration] = []
    for x in p.periods:
        r = rows.get(x.iteration_id) if x.iteration_id else None
        if r is None:
            r = Iteration(team_id=t.id, number=x.number, starts_on=x.starts_on, ends_on=x.ends_on, auto=True)
            db.add(r)
        elif (r.starts_on, r.ends_on) == (x.starts_on, x.ends_on):
            continue
        r.starts_on, r.ends_on = x.starts_on, x.ends_on
        touched.append(r)
    t.iteration_seq = p.seq
    await db.flush()
    return [PlannedPeriod(**vars(x)) for x in p.periods], touched, p.delete


def push_deleted(t: Team, p, ids: list[uuid.UUID]) -> None:
    for i in ids:
        context_sync.push(context_sync.envelope(0, t.workspace_id, getattr(p, "user_id", None), "iteration", i,
                                                "deleted", None, None))  # fmt: skip


async def destination(db: AsyncSession, it: Iteration, t: Team, dest: str | uuid.UUID) -> Iteration | None:
    if dest == "backlog":
        return None
    if dest == "next":
        q = (select(Iteration).where(Iteration.team_id == t.id, Iteration.closed_at.is_(None),
                                     Iteration.starts_on > it.ends_on).order_by(Iteration.starts_on).limit(1))  # fmt: skip
        nxt = (await db.execute(q)).scalar_one_or_none()
        if nxt is None:
            raise conflict("there is no next iteration: create one, or move the issues to the backlog")
        return nxt
    target = await db.get(Iteration, dest)
    if not target or target.team_id != t.id or target.id == it.id:
        raise invalid("destination is not another iteration of this team")
    if target.closed_at is not None:
        raise invalid("destination iteration is closed")
    return target


async def close(db: AsyncSession, p, it: Iteration, t: Team, dest: str | uuid.UUID):
    """Close the iteration and move its unfinished issues. Commits (one activity row) and syncs the moved issues."""
    await db.refresh(it, with_for_update=True)  # two closers (API and sweep): the second sees it closed
    if it.closed_at is not None:
        raise conflict("iteration is already closed")
    if it.starts_on > today(t):
        raise conflict("a planned iteration cannot be closed: delete it instead")
    target = await destination(db, it, t, dest)
    q = select(Issue).where(Issue.iteration_id == it.id, Issue.status.not_in(FINISHED))
    moved = list((await db.execute(q)).scalars())
    if moved:
        await db.execute(update(Issue).where(Issue.id.in_([i.id for i in moved]))
                         .values(iteration_id=target and target.id))  # fmt: skip
    it.closed_at = datetime.now(UTC)
    await db.flush()
    for i in moved:
        await db.refresh(i)
    issues = [IssueOut.model_validate(i) for i in moved]
    [o] = await out(db, t, [it])
    to = (await out(db, t, [target]))[0] if target else None
    await events.commit(db, p, ws_id=t.workspace_id, entity="iteration", entity_id=it.id, action="updated",
                        changes={"closed": True, "issues_moved": len(moved), "destination": to and to.id}, data=o)  # fmt: skip
    context_sync.upsert(t.workspace_id, p, "issue", issues)
    return o, len(moved), to


async def roll_over(db: AsyncSession) -> int:
    """Close ended iterations of `next` / `backlog` teams; `review` ones wait under "Awaiting closure".
    Safe on several replicas: close() locks the iteration row, the second closer sees it closed."""
    closed = 0
    q = (
        select(Iteration.id)
        .join(Team, Team.id == Iteration.team_id)
        .where(
            Iteration.closed_at.is_(None),
            Iteration.ends_on <= datetime.now(UTC).date() + timedelta(days=1),
            Team.iteration_rollover != IterationRollover.review,
        )
    )  # fmt: skip  (any zone's yesterday)
    for iid in list((await db.execute(q)).scalars()):
        it = await db.get(Iteration, iid)
        t = await db.get(Team, it.team_id)
        if it.ends_on >= today(t):  # still running where the team is
            continue
        dest = "next" if t.iteration_rollover == IterationRollover.next else "backlog"
        try:
            await close(db, None, it, t, dest)
            closed += 1
        except (
            HTTPException
        ):  # no next iteration (yet), or closed meanwhile: it waits under "Awaiting closure"
            await db.rollback()
    return closed
