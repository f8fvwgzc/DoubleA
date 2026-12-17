"""Team labels (R83): a team's own labels, next to the workspace labels. Managed from the team settings dialog.

Listing needs team.read. A team label is created, renamed, recolored and deleted with team.update (team owner,
workspace admin); a workspace label with workspace.update. Deleting a label takes it off its issues.
"""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Label, Team, issue_labels
from ..schemas import LabelOut, LabelUpdate, TeamLabelIn
from ..utils import access
from ..utils.errors import conflict, not_found

router = APIRouter(prefix="/api/v1", tags=["labels"])


async def _out(db: AsyncSession, rows: list[Label]) -> list[LabelOut]:
    ids = [r.id for r in rows]
    q = (
        select(issue_labels.c.label_id, func.count())
        .where(issue_labels.c.label_id.in_(ids))
        .group_by(issue_labels.c.label_id)
    )
    n = dict((await db.execute(q)).all()) if ids else {}
    res = []
    for r in rows:
        o = LabelOut.model_validate(r)
        o.issue_count = n.get(r.id, 0)
        res.append(o)
    return res


async def _taken(db: AsyncSession, t: Team, name: str, skip: uuid.UUID | None = None) -> None:
    """One name per team: its own labels and the workspace labels it also sees."""
    q = select(Label.id).where(Label.workspace_id == t.workspace_id, func.lower(Label.name) == name.strip().lower(),
                               or_(Label.team_id.is_(None), Label.team_id == t.id))  # fmt: skip
    if skip:
        q = q.where(Label.id != skip)
    if (await db.execute(q.limit(1))).first():
        raise conflict(f'a label named "{name.strip()}" already exists')


async def _label(db: AsyncSession, p: Principal, label_id: uuid.UUID) -> tuple[Label, Team | None]:
    lb = await db.get(Label, label_id)
    if not lb:
        raise not_found("label")
    if lb.team_id is None:
        await authz.check(db, p, "workspace.update", authz.workspace(lb.workspace_id))
        return lb, None
    t = await access.team(db, p, lb.team_id)
    await authz.check(db, p, "team.update", authz.team(t))
    return lb, t


@router.get("/teams/{team_id}/labels")
async def list_team_labels(
    team_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[LabelOut]:
    """This team's labels first, then the workspace labels (team_id null), each by name."""
    t = await access.team(db, p, team_id)
    await authz.check(db, p, "team.read", authz.team(t))
    q = (select(Label).where(Label.workspace_id == t.workspace_id, or_(Label.team_id == t.id, Label.team_id.is_(None)))
         .order_by(Label.team_id.is_(None), func.lower(Label.name)))  # fmt: skip
    return await _out(db, list((await db.execute(q)).scalars()))


@router.post("/teams/{team_id}/labels", status_code=201)
async def create_team_label(
    team_id: uuid.UUID, body: TeamLabelIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> LabelOut:
    t = await access.team(db, p, team_id, lock=True)  # lock: two creates of one name
    await authz.check(db, p, "team.update", authz.team(t))
    await _taken(db, t, body.name)
    lb = Label(workspace_id=t.workspace_id, team_id=t.id, name=body.name.strip(), color=body.color)
    db.add(lb)
    await db.flush()
    [o] = await _out(db, [lb])
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="label", entity_id=lb.id, action="created", data=o
    )
    return o


@router.patch("/labels/{label_id}")
async def update_label(
    label_id: uuid.UUID,
    body: LabelUpdate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> LabelOut:
    lb, t = await _label(db, p, label_id)
    data = body.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in data:
        data["name"] = data["name"].strip()
        if t is not None:
            await _taken(db, t, data["name"], skip=lb.id)
    for k, v in data.items():
        setattr(lb, k, v)
    await db.flush()
    [o] = await _out(db, [lb])
    await events.commit(db, p, ws_id=lb.workspace_id, entity="label", entity_id=lb.id, action="updated",
                        changes=data, data=o)  # fmt: skip
    return o


@router.delete("/labels/{label_id}", status_code=204)
async def delete_label(
    label_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> Response:
    lb, t = await _label(db, p, label_id)
    q = delete(issue_labels).where(issue_labels.c.label_id == lb.id).returning(issue_labels.c.issue_id)
    issues = [str(i) for i in (await db.execute(q)).scalars()]
    await db.delete(lb)
    await events.commit(db, p, ws_id=lb.workspace_id, entity="label", entity_id=lb.id, action="deleted",
                        changes={"team_id": t and t.id, "issue_ids": issues})  # fmt: skip
    return Response(status_code=204)
