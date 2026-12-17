"""Iterations (R84, specs/iterations.md): a team's planning periods, its cadence, closing and the sweep.

Reading needs team.read; creating, editing, closing and the cadence need team.update (team owner, workspace admin).
"""

import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import SessionLocal, get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Issue, Iteration, Team
from ..schemas import (
    IssueOut,
    IterationClose,
    IterationClosed,
    IterationIn,
    IterationOut,
    IterationSettings,
    IterationSettingsOut,
    IterationUpdate,
)
from ..utils import access, context_sync
from ..utils import iteration_ops as ops
from ..utils.errors import conflict, invalid, not_found

router = APIRouter(prefix="/api/v1", tags=["iterations"])
log = logging.getLogger("work-svc.iterations")
SWEEP_EVERY = 600  # seconds


async def _team(db: AsyncSession, p: Principal, team_id: uuid.UUID, action: str, lock: bool = False) -> Team:
    t = await access.team(db, p, team_id, lock=lock)
    await authz.check(db, p, action, authz.team(t))
    return t


async def _iteration(db: AsyncSession, p: Principal, iteration_id: uuid.UUID) -> tuple[Iteration, Team]:
    it = await db.get(Iteration, iteration_id)
    if not it:
        raise not_found("iteration")
    return it, await _team(db, p, it.team_id, "team.update", lock=True)


async def _publish(
    db: AsyncSession, p: Principal | None, t: Team, touched: list, gone: list, changes: dict
) -> None:
    """One team activity row (realtime refreshes the list), then the graph gets the iterations."""
    items = await ops.out(db, t, touched)
    await events.commit(db, p, ws_id=t.workspace_id, entity="team", entity_id=t.id, action="updated",
                        changes={**changes, "iterations_planned": len(touched), "iterations_deleted": len(gone)})  # fmt: skip
    context_sync.upsert(t.workspace_id, p, "iteration", items)
    ops.push_deleted(t, p, gone)


async def replan(db: AsyncSession, p: Principal, t: Team, changes: dict) -> IterationSettingsOut:
    periods, touched, gone = await ops.apply_plan(db, t)
    await _publish(db, p, t, touched, gone, changes)
    s = ops.settings_of(t)
    return IterationSettingsOut(**s.model_dump(), configured=s.anchor is not None, periods=periods)


@router.get("/teams/{team_id}/iterations")
async def list_iterations(
    team_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[IterationOut]:
    t = await _team(db, p, team_id, "team.read")
    return await ops.out(db, t, await ops.of_team(db, t.id))


@router.post("/teams/{team_id}/iterations", status_code=201)
async def create_iteration(
    team_id: uuid.UUID, body: IterationIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> IterationOut:
    t = await _team(db, p, team_id, "team.update", lock=True)  # lock for the number and the overlap check
    if body.ends_on < body.starts_on:
        raise invalid("the end date is before the start date")
    if hit := ops.overlaps(await ops.of_team(db, t.id), body.starts_on, body.ends_on):
        raise conflict(f"overlaps Iteration {hit.number} ({hit.starts_on} – {hit.ends_on})")
    t.iteration_seq += 1
    it = Iteration(team_id=t.id, number=t.iteration_seq, **body.model_dump())
    db.add(it)
    await db.flush()
    [o] = await ops.out(db, t, [it])
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="iteration", entity_id=it.id, action="created", data=o
    )
    return o


@router.patch("/iterations/{iteration_id}")
async def update_iteration(
    iteration_id: uuid.UUID,
    body: IterationUpdate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> IterationOut:
    it, t = await _iteration(db, p, iteration_id)
    data = body.model_dump(exclude_unset=True)
    if it.closed_at is not None and ({"starts_on", "ends_on"} & data.keys()):
        raise conflict("a closed iteration keeps its dates")
    starts, ends = data.get("starts_on") or it.starts_on, data.get("ends_on") or it.ends_on
    if ends < starts:
        raise invalid("the end date is before the start date")
    if hit := ops.overlaps(await ops.of_team(db, t.id), starts, ends, skip=it.id):
        raise conflict(f"overlaps Iteration {hit.number} ({hit.starts_on} – {hit.ends_on})")
    data.pop("starts_on", None), data.pop("ends_on", None)
    for k, v in {**data, "starts_on": starts, "ends_on": ends}.items():
        setattr(it, k, v)
    if {"starts_on", "ends_on"} & body.model_fields_set:
        it.auto = False  # dates set by hand: the cadence leaves it alone from now on
    await db.flush()
    [o] = await ops.out(db, t, [it])
    changes = body.model_dump(exclude_unset=True, mode="json")
    await events.commit(db, p, ws_id=t.workspace_id, entity="iteration", entity_id=it.id, action="updated",
                        changes=changes, data=o)  # fmt: skip
    return o


@router.delete("/iterations/{iteration_id}", status_code=204)
async def delete_iteration(
    iteration_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> Response:
    it, t = await _iteration(db, p, iteration_id)
    if it.starts_on <= ops.today(t) or it.closed_at is not None:
        raise conflict("only a planned iteration can be deleted: close a started one instead")
    rows = list((await db.execute(select(Issue).where(Issue.iteration_id == it.id))).scalars())
    if rows:
        await db.execute(update(Issue).where(Issue.iteration_id == it.id).values(iteration_id=None))
    await db.delete(it)
    await db.flush()
    for i in rows:
        await db.refresh(i)
    issues = [IssueOut.model_validate(i) for i in rows]
    await events.commit(db, p, ws_id=t.workspace_id, entity="iteration", entity_id=it.id, action="deleted",
                        changes={"team_id": t.id, "issues_moved": len(rows)})  # fmt: skip
    context_sync.upsert(t.workspace_id, p, "issue", issues)
    return Response(status_code=204)


@router.post("/iterations/{iteration_id}/close")
async def close_iteration(
    iteration_id: uuid.UUID,
    body: IterationClose,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> IterationClosed:
    """Review to close: unfinished issues (not Done or Canceled) go to the destination, then it is closed."""
    it, t = await _iteration(db, p, iteration_id)
    o, moved, to = await ops.close(db, p, it, t, body.destination)
    return IterationClosed(iteration=o, moved=moved, destination=to)


@router.get("/teams/{team_id}/iteration-settings")
async def get_iteration_settings(
    team_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> IterationSettingsOut:
    t = await _team(db, p, team_id, "team.read")
    s = ops.settings_of(t)
    periods = await ops.preview(db, t, s) if s.auto else []
    return IterationSettingsOut(**s.model_dump(), configured=s.anchor is not None, periods=periods)


@router.post("/teams/{team_id}/iteration-settings/preview")
async def preview_iteration_settings(
    team_id: uuid.UUID,
    body: IterationSettings,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> IterationSettingsOut:
    """Periods after change: what saving these settings would give. Nothing is saved."""
    t = await _team(db, p, team_id, "team.update")
    periods = await ops.preview(db, t, body) if body.auto else []
    return IterationSettingsOut(**body.model_dump(), configured=body.anchor is not None, periods=periods)


@router.put("/teams/{team_id}/iteration-settings")
async def save_iteration_settings(
    team_id: uuid.UUID,
    body: IterationSettings,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> IterationSettingsOut:
    t = await _team(db, p, team_id, "team.update", lock=True)
    if body.auto and body.anchor is None:
        raise invalid("pick a start date for the schedule")
    t.iteration_auto, t.iteration_weeks, t.iteration_anchor = body.auto, body.weeks, body.anchor
    t.iteration_ahead, t.iteration_rollover, t.iteration_tz = body.ahead, body.rollover, body.timezone
    return await replan(db, p, t, {"iteration_settings": body.model_dump(mode="json")})


async def sweep_once() -> dict:
    """Plan every automatic cadence, then roll over ended iterations (`review` ones wait for a person)."""
    planned = 0
    async with SessionLocal() as db:
        q = select(Team.id).where(Team.iteration_auto, Team.iteration_anchor.is_not(None))
        for tid in list((await db.execute(q)).scalars()):
            t = await db.get(Team, tid, with_for_update=True)
            _, touched, gone = await ops.apply_plan(db, t)
            if touched or gone:
                planned += len(touched)
                await _publish(db, None, t, touched, gone, {})
            else:
                await db.commit()
        closed = await ops.roll_over(db)
    return {"planned": planned, "closed": closed}


async def sweep_forever() -> None:
    while True:
        await asyncio.sleep(SWEEP_EVERY)
        try:
            if (r := await sweep_once())["planned"] or r["closed"]:
                log.info("iteration sweep: %s", r)
        except Exception:  # noqa: BLE001
            log.exception("iteration sweep failed")
