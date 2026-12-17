"""Issues: workspace-wide list (local-first cache), search, CRUD, relations."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Issue, IssueRelation, Iteration, Label, Milestone, Status, Task, Team, issue_labels
from ..schemas import IssueCreate, IssueFilter, IssueOut, IssueUpdate, RelationIn, RelationOut
from ..utils import access
from ..utils.errors import invalid, not_found
lazy from . import codex_threads, inbox

router = APIRouter(prefix="/api/v1", tags=["issues"])

ORDER = {
    "priority": [
        func.nullif(Issue.priority, 0).asc().nulls_last(),
        Issue.sort_order,
        Issue.updated_at.desc(),
    ],
    "updated": [Issue.updated_at.desc()],
    "created": [Issue.created_at.desc()],
    "estimate": [Issue.estimate.desc().nulls_last()],
    "due_date": [Issue.due_date.asc().nulls_last()],
}


async def outs(db: AsyncSession, issues: list[Issue]) -> list[IssueOut]:
    """IssueOut with task counts."""
    counts: dict[uuid.UUID, tuple[int, int]] = {}
    if ids := [i.id for i in issues]:
        rows = await db.execute(
            select(Task.issue_id, func.count(), func.count().filter(Task.status == Status.done))
            .where(Task.issue_id.in_(ids))
            .group_by(Task.issue_id)
        )
        counts = {r[0]: (r[1], r[2]) for r in rows}
    out = []
    for i in issues:
        o = IssueOut.model_validate(i)
        o.task_count, o.task_done = counts.get(i.id, (0, 0))
        out.append(o)
    return out


def apply_filter(q: Select, f: IssueFilter) -> Select:
    for col, val in ((Issue.team_id, f.team_id), (Issue.project_id, f.project_id),
                     (Issue.milestone_id, f.milestone_id), (Issue.iteration_id, f.iteration_id)):  # fmt: skip
        if val:
            q = q.where(col == val)
    for col, vals in (
        (Issue.status, f.status),
        (Issue.priority, f.priority),
        (Issue.assignee_id, f.assignee_ids),
    ):
        if vals:
            q = q.where(col.in_(vals))
    if f.label_ids:
        q = q.where(
            Issue.id.in_(select(issue_labels.c.issue_id).where(issue_labels.c.label_id.in_(f.label_ids)))
        )
    if f.q:
        like = f"%{f.q}%"
        q = q.where(or_(Issue.title.ilike(like), Issue.identifier.ilike(like), Issue.description.ilike(like)))
    return q


async def search(
    db: AsyncSession, ws_id: uuid.UUID, f: IssueFilter, order_by: str = "priority"
) -> list[IssueOut]:
    q = (
        select(Issue)
        .join(Team, Team.id == Issue.team_id)
        .where(Team.workspace_id == ws_id, Issue.archived_at.is_(None))
    )
    q = apply_filter(q, f).order_by(*ORDER.get(order_by, ORDER["priority"])).limit(5000)
    return await outs(db, list((await db.execute(q)).scalars()))


@router.get("/workspaces/{ws_id}/issues")
async def list_workspace_issues(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[IssueOut]:
    """Every open issue of the workspace. The UI caches this once and filters in memory."""
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    return await search(db, ws_id, IssueFilter())


@router.post("/workspaces/{ws_id}/issues/search")
async def search_issues(
    ws_id: uuid.UUID, f: IssueFilter, order_by: str = "priority",
    p: Principal = Depends(current), db: AsyncSession = Depends(get_db),
) -> list[IssueOut]:  # fmt: skip
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    return await search(db, ws_id, f, order_by)


async def _labels(db: AsyncSession, t: Team, ids: list[uuid.UUID]) -> list[Label]:
    if not ids:
        return []
    labels = list(
        (
            await db.execute(
                select(Label).where(  # workspace labels, or this team's own (R83)
                    Label.id.in_(ids),
                    Label.workspace_id == t.workspace_id,
                    or_(Label.team_id.is_(None), Label.team_id == t.id),
                )
            )
        ).scalars()
    )
    if len(labels) != len(set(ids)):
        raise invalid("unknown label")
    return labels


async def _check_milestone(db: AsyncSession, project_id: uuid.UUID, milestone_id: uuid.UUID | None) -> None:
    if milestone_id is not None:
        m = await db.get(Milestone, milestone_id)
        if not m or m.project_id != project_id:
            raise invalid("milestone is not in this issue's project")


async def _check_iteration(db: AsyncSession, team_id: uuid.UUID, iteration_id: uuid.UUID | None) -> None:
    """An issue joins an open iteration of its own team (R84)."""
    if iteration_id is not None:
        it = await db.get(Iteration, iteration_id)
        if not it or it.team_id != team_id:
            raise invalid("iteration is not in this issue's team")
        if it.closed_at is not None:
            raise invalid("iteration is closed")


def _status_times(i: Issue) -> None:
    now = datetime.now(UTC)
    i.completed_at = now if i.status == Status.done else None
    i.canceled_at = now if i.status == Status.canceled else None


@router.post("/issues", status_code=201)
async def create_issue(
    body: IssueCreate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> IssueOut:
    pr, _ = await access.project(db, p, body.project_id)
    t = await access.team(db, p, pr.team_id, lock=True)  # lock for the issue number
    await authz.check(db, p, "issue.create", authz.project(pr, t))
    access.check_estimate(t, body.estimate)
    await _check_milestone(db, pr.id, body.milestone_id)
    await _check_iteration(db, t.id, body.iteration_id)
    t.issue_seq += 1
    data = body.model_dump(exclude={"label_ids"})
    # Every issue starts in Backlog (R85), on top of it like Linear: below the team's lowest sort_order.
    top = await db.scalar(
        select(func.min(Issue.sort_order)).where(Issue.team_id == t.id, Issue.status == Status.backlog)
    )
    data["sort_order"] = (top if top is not None else 1.0) - 1.0
    i = Issue(
        team_id=t.id, number=t.issue_seq, identifier=f"{t.key}-{t.issue_seq}", creator_id=p.user_id, **data
    )
    i.labels = await _labels(db, t, body.label_ids)
    _status_times(i)
    db.add(i)
    await db.flush()
    await inbox.subscribe(db, i.id, {p.user_id, i.assignee_id})
    if i.assignee_id and i.assignee_id != p.user_id:
        inbox.notify(db, p, i, t.workspace_id, "assigned", {i.assignee_id}, f"{i.identifier} assigned to you")
    out = (await outs(db, [i]))[0]
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="issue", entity_id=i.id, action="created", data=out
    )
    await codex_threads.on_assigned(db, p, i, t, None, None)  # a code agent assignee starts work (R87)
    return out


@router.get("/issues/{issue_id}")
async def get_issue(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> IssueOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    return (await outs(db, [i]))[0]


@router.patch("/issues/{issue_id}")
async def update_issue(
    issue_id: uuid.UUID,
    body: IssueUpdate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> IssueOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    data = body.model_dump(exclude_unset=True)
    if "estimate" in data:
        access.check_estimate(t, data["estimate"])
    if "milestone_id" in data:
        await _check_milestone(db, i.project_id, data["milestone_id"])
    if "iteration_id" in data:
        await _check_iteration(db, t.id, data["iteration_id"])
    if "label_ids" in data:
        i.labels = await _labels(db, t, data.pop("label_ids") or [])
    old_status, old_assignee = i.status, i.assignee_id
    for k, v in data.items():
        setattr(i, k, v)
    if i.status != old_status:
        _status_times(i)
        watchers = await inbox.subscribers(db, i.id)
        inbox.notify(
            db, p, i, t.workspace_id, "status", watchers, f"{i.identifier} moved to {i.status.value}"
        )
    if i.assignee_id and i.assignee_id != old_assignee:
        await inbox.subscribe(db, i.id, {i.assignee_id})
        if i.assignee_id != p.user_id:
            inbox.notify(
                db, p, i, t.workspace_id, "assigned", {i.assignee_id}, f"{i.identifier} assigned to you"
            )
    await db.flush()
    await db.refresh(i)
    out = (await outs(db, [i]))[0]
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="issue",
        entity_id=i.id,
        action="updated",
        changes=body.model_dump(exclude_unset=True),
        data=out,
    )
    await codex_threads.on_assigned(db, p, i, t, None, old_assignee)  # a code agent assignee starts work (R87)
    return out


@router.delete("/issues/{issue_id}", status_code=204)
async def delete_issue(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.delete", authz.issue(i, t))
    await db.delete(i)
    await events.commit(db, p, ws_id=t.workspace_id, entity="issue", entity_id=i.id, action="deleted")


@router.get("/issues/{issue_id}/relations", tags=["relations"])
async def list_relations(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[RelationOut]:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    q = select(IssueRelation).where(
        or_(IssueRelation.issue_id == i.id, IssueRelation.related_issue_id == i.id)
    )
    return [RelationOut.model_validate(r) for r in (await db.execute(q)).scalars()]


@router.post("/issues/{issue_id}/relations", tags=["relations"], status_code=201)
async def add_relation(
    issue_id: uuid.UUID, body: RelationIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> RelationOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    other, _ = await access.issue(db, p, body.related_issue_id)
    if other.id == i.id:
        raise invalid("an issue cannot relate to itself")
    r = IssueRelation(issue_id=i.id, related_issue_id=other.id, type=body.type, creator_id=p.user_id)
    db.add(r)
    await db.flush()
    out = RelationOut.model_validate(r)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="relation", entity_id=r.id, action="created", data=out
    )
    return out


@router.delete("/relations/{relation_id}", tags=["relations"], status_code=204)
async def delete_relation(
    relation_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    r = await db.get(IssueRelation, relation_id)
    if not r:
        raise not_found("relation")
    i, t = await access.issue(db, p, r.issue_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    await db.delete(r)
    await events.commit(db, p, ws_id=t.workspace_id, entity="relation", entity_id=r.id, action="deleted")
