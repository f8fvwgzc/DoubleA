import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import access
from ..auth import roles as R
from ..auth.deps import Principal, current_principal, require
from ..clients import edge, graph_sync, node
from ..db import get_db
from ..models import Comment, Issue, Label, Milestone, Status, Task, Team, issue_labels
from ..schemas import (
    CommentIn,
    CommentOut,
    IssueCreate,
    IssueFilter,
    IssueOut,
    IssueUpdate,
    TaskCreate,
    TaskOut,
    TaskUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["issues"])


def _issue_graph(i: Issue) -> tuple[list[dict], list[dict]]:
    nodes = [node("Issue", i.id, identifier=i.identifier, title=i.title, status=i.status, priority=i.priority, estimate=i.estimate)]
    edges = [edge("Issue", i.id, "IN_PROJECT", "Project", i.project_id), edge("Issue", i.id, "CREATED_BY", "User", i.creator_id)]
    if i.assignee_id:
        edges.append(edge("Issue", i.id, "ASSIGNED_TO", "User", i.assignee_id))
    if i.milestone_id:
        edges.append(edge("Issue", i.id, "IN_MILESTONE", "Milestone", i.milestone_id))
    for lb in i.labels:
        nodes.append(node("Label", lb.id, name=lb.name))
        edges.append(edge("Issue", i.id, "HAS_LABEL", "Label", lb.id))
    return nodes, edges


async def _with_task_counts(db: AsyncSession, issues: list[Issue]) -> list[IssueOut]:
    ids = [i.id for i in issues]
    counts: dict[uuid.UUID, tuple[int, int]] = {}
    if ids:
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
    if f.team_id:
        q = q.where(Issue.team_id == f.team_id)
    if f.project_id:
        q = q.where(Issue.project_id == f.project_id)
    if f.milestone_id:
        q = q.where(Issue.milestone_id == f.milestone_id)
    if f.status:
        q = q.where(Issue.status.in_(f.status))
    if f.priority:
        q = q.where(Issue.priority.in_(f.priority))
    if f.assignee_ids:
        q = q.where(Issue.assignee_id.in_(f.assignee_ids))
    if f.label_ids:
        q = q.where(Issue.id.in_(select(issue_labels.c.issue_id).where(issue_labels.c.label_id.in_(f.label_ids))))
    if f.q:
        like = f"%{f.q}%"
        q = q.where(or_(Issue.title.ilike(like), Issue.identifier.ilike(like), Issue.description.ilike(like)))
    return q


ORDER = {
    "priority": [func.nullif(Issue.priority, 0).asc().nulls_last(), Issue.updated_at.desc()],
    "updated": [Issue.updated_at.desc()],
    "created": [Issue.created_at.desc()],
    "estimate": [Issue.estimate.desc().nulls_last()],
    "due_date": [Issue.due_date.asc().nulls_last()],
}


async def search_issues(db: AsyncSession, p: Principal, ws_id: uuid.UUID, f: IssueFilter, order_by: str = "priority", limit: int = 500) -> list[IssueOut]:
    q = select(Issue).join(Team, Team.id == Issue.team_id).where(Team.workspace_id == ws_id)
    q = apply_filter(q, f).order_by(*ORDER.get(order_by, ORDER["priority"])).limit(limit)
    return await _with_task_counts(db, list((await db.execute(q)).scalars()))


@router.post("/workspaces/{ws_id}/issues/search")
async def search(ws_id: uuid.UUID, f: IssueFilter, order_by: str = "priority", p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[IssueOut]:
    await access.workspace(db, p, ws_id)
    return await search_issues(db, p, ws_id, f, order_by)


@router.get("/projects/{project_id}/issues")
async def list_project_issues(project_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[IssueOut]:
    pr, t = await access.project(db, p, project_id)
    return await search_issues(db, p, t.workspace_id, IssueFilter(project_id=pr.id))


async def _labels(db: AsyncSession, t: Team, ids: list[uuid.UUID]) -> list[Label]:
    if not ids:
        return []
    labels = list((await db.execute(select(Label).where(Label.id.in_(ids), Label.workspace_id == t.workspace_id))).scalars())
    if len(labels) != len(set(ids)):
        raise HTTPException(422, "unknown label")
    return labels


async def _check_milestone(db: AsyncSession, project_id: uuid.UUID, milestone_id: uuid.UUID | None) -> None:
    if milestone_id is None:
        return
    m = await db.get(Milestone, milestone_id)
    if not m or m.project_id != project_id:
        raise HTTPException(422, "milestone is not in this issue's project")


def _status_times(i: Issue) -> None:
    now = datetime.now(UTC)
    i.completed_at = now if i.status == Status.done else None
    i.canceled_at = now if i.status == Status.canceled else None


@router.post("/issues", status_code=201)
async def create_issue(body: IssueCreate, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> IssueOut:
    pr, _ = await access.project(db, p, body.project_id)
    t = await access.team(db, p, pr.team_id, lock=True)  # lock for the issue number
    access.check_estimate(t, body.estimate)
    await _check_milestone(db, pr.id, body.milestone_id)
    t.issue_seq += 1
    data = body.model_dump(exclude={"label_ids"})
    i = Issue(team_id=t.id, number=t.issue_seq, identifier=f"{t.key}-{t.issue_seq}", creator_id=p.user.id, **data)
    i.labels = await _labels(db, t, body.label_ids)
    _status_times(i)
    db.add(i)
    await db.commit()
    await db.refresh(i)
    graph_sync(*_issue_graph(i))
    return (await _with_task_counts(db, [i]))[0]


@router.get("/issues/{issue_id}")
async def get_issue(issue_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> IssueOut:
    i, _ = await access.issue(db, p, issue_id)
    return (await _with_task_counts(db, [i]))[0]


@router.patch("/issues/{issue_id}")
async def update_issue(issue_id: uuid.UUID, body: IssueUpdate, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> IssueOut:
    i, t = await access.issue(db, p, issue_id)
    data = body.model_dump(exclude_unset=True)
    if "estimate" in data:
        access.check_estimate(t, data["estimate"])
    if "milestone_id" in data:
        await _check_milestone(db, i.project_id, data["milestone_id"])
    if "label_ids" in data:
        i.labels = await _labels(db, t, data.pop("label_ids") or [])
    old_status = i.status
    for k, v in data.items():
        setattr(i, k, v)
    if i.status != old_status:
        _status_times(i)
    await db.commit()
    await db.refresh(i)
    graph_sync(*_issue_graph(i))
    return (await _with_task_counts(db, [i]))[0]


@router.delete("/issues/{issue_id}", status_code=204)
async def delete_issue(issue_id: uuid.UUID, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> None:
    i, _ = await access.issue(db, p, issue_id)
    task_ids = list((await db.execute(select(Task.id).where(Task.issue_id == i.id))).scalars())
    await db.delete(i)
    await db.commit()
    graph_sync([], deletes=[{"label": "Issue", "id": str(issue_id)}] + [{"label": "Task", "id": str(x)} for x in task_ids])


# ---------- tasks (1 issue - many tasks) ----------
def _task_graph(t: Task) -> tuple[list[dict], list[dict]]:
    edges = [edge("Task", t.id, "PART_OF", "Issue", t.issue_id)]
    if t.assignee_id:
        edges.append(edge("Task", t.id, "ASSIGNED_TO", "User", t.assignee_id))
    return [node("Task", t.id, title=t.title, status=t.status, source=t.source)], edges


@router.get("/issues/{issue_id}/tasks", tags=["tasks"])
async def list_tasks(issue_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[TaskOut]:
    await access.issue(db, p, issue_id)
    rows = (await db.execute(select(Task).where(Task.issue_id == issue_id).order_by(Task.sort_order, Task.created_at))).scalars()
    return [TaskOut.model_validate(t) for t in rows]


@router.post("/issues/{issue_id}/tasks", tags=["tasks"], status_code=201)
async def create_task(issue_id: uuid.UUID, body: TaskCreate, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> TaskOut:
    i, t = await access.issue(db, p, issue_id)
    access.check_estimate(t, body.estimate)
    task = Task(issue_id=i.id, **body.model_dump())
    db.add(task)
    await db.commit()
    graph_sync(*_task_graph(task))
    return TaskOut.model_validate(task)


@router.patch("/tasks/{task_id}", tags=["tasks"])
async def update_task(task_id: uuid.UUID, body: TaskUpdate, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> TaskOut:
    task, _, t = await access.task(db, p, task_id)
    data = body.model_dump(exclude_unset=True)
    if "estimate" in data:
        access.check_estimate(t, data["estimate"])
    for k, v in data.items():
        setattr(task, k, v)
    await db.commit()
    graph_sync(*_task_graph(task))
    return TaskOut.model_validate(task)


@router.delete("/tasks/{task_id}", tags=["tasks"], status_code=204)
async def delete_task(task_id: uuid.UUID, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> None:
    task, _, _ = await access.task(db, p, task_id)
    await db.delete(task)
    await db.commit()
    graph_sync([], deletes=[{"label": "Task", "id": str(task_id)}])


# ---------- comments ----------
@router.get("/issues/{issue_id}/comments", tags=["comments"])
async def list_comments(issue_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[CommentOut]:
    await access.issue(db, p, issue_id)
    rows = (await db.execute(select(Comment).where(Comment.issue_id == issue_id).order_by(Comment.created_at))).scalars()
    return [CommentOut.model_validate(c) for c in rows]


@router.post("/issues/{issue_id}/comments", tags=["comments"], status_code=201)
async def add_comment(issue_id: uuid.UUID, body: CommentIn, p: Principal = Depends(require(R.COMMENT)), db: AsyncSession = Depends(get_db)) -> CommentOut:
    i, _ = await access.issue(db, p, issue_id)
    c = Comment(issue_id=i.id, author_id=p.user.id, body=body.body)
    db.add(c)
    await db.commit()
    graph_sync(
        [node("Comment", c.id, body=c.body[:500])],
        [edge("Comment", c.id, "ON_ISSUE", "Issue", i.id), edge("User", p.user.id, "COMMENTED", "Comment", c.id)],
    )
    return CommentOut.model_validate(c)


# ---------- context graph (read from context-svc / Neo4j) ----------
@router.get("/issues/{issue_id}/graph", tags=["graph"])
async def issue_graph(issue_id: uuid.UUID, depth: int = 1, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> dict:
    from ..clients import context

    await access.issue(db, p, issue_id)
    try:
        return await context.call("graph.neighbors", {"label": "Issue", "id": str(issue_id), "depth": min(depth, 2)})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"context-svc: {e}") from e
