"""Tasks (one issue - many tasks) and comments."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Comment, Task
from ..schemas import CommentIn, CommentOut, TaskCreate, TaskOut, TaskUpdate
from ..utils import access, public_ids
lazy from . import codex_threads, inbox

router = APIRouter(prefix="/api/v1", tags=["tasks"])


@router.get("/issues/{issue_id}/tasks")
async def list_tasks(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[TaskOut]:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    q = select(Task).where(Task.issue_id == i.id).order_by(Task.sort_order, Task.created_at)
    return [TaskOut.model_validate(x) for x in (await db.execute(q)).scalars()]


@router.post("/issues/{issue_id}/tasks", status_code=201)
async def create_task(
    issue_id: uuid.UUID, body: TaskCreate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TaskOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "task.write", authz.issue(i, t))
    access.check_estimate(t, body.estimate)
    task = Task(issue_id=i.id, **body.model_dump())
    await public_ids.number_tasks(db, i, [task])
    db.add(task)
    await db.flush()
    out = TaskOut.model_validate(task)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="task", entity_id=task.id, action="created", data=out
    )
    await codex_threads.on_assigned(db, p, i, t, task, None)  # a code agent assignee starts work (R87)
    return out


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: uuid.UUID, body: TaskUpdate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TaskOut:
    task, i, t = await access.task(db, p, task_id)
    await authz.check(db, p, "task.write", authz.issue(i, t))
    data = body.model_dump(exclude_unset=True)
    if "estimate" in data:
        access.check_estimate(t, data["estimate"])
    old_assignee = task.assignee_id
    for k, v in data.items():
        setattr(task, k, v)
    await db.flush()
    out = TaskOut.model_validate(task)
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="task",
        entity_id=task.id,
        action="updated",
        changes=data,
        data=out,
    )
    await codex_threads.on_assigned(db, p, i, t, task, old_assignee)  # a code agent assignee starts work (R87)
    return out


@router.delete("/tasks/{task_id}", status_code=204)
async def delete_task(
    task_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    task, i, t = await access.task(db, p, task_id)
    await authz.check(db, p, "task.write", authz.issue(i, t))
    await db.delete(task)
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="task",
        entity_id=task.id,
        action="deleted",
        changes={"issue_id": i.id},
    )


@router.get("/issues/{issue_id}/comments", tags=["comments"])
async def list_comments(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[CommentOut]:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    q = select(Comment).where(Comment.issue_id == i.id).order_by(Comment.created_at)
    return [CommentOut.model_validate(c) for c in (await db.execute(q)).scalars()]


@router.post("/issues/{issue_id}/comments", tags=["comments"], status_code=201)
async def add_comment(
    issue_id: uuid.UUID, body: CommentIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> CommentOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "comment.create", authz.issue(i, t))
    c = Comment(issue_id=i.id, author_id=p.user_id, body=body.body, parent_id=body.parent_id)
    db.add(c)
    await db.flush()
    watchers = await inbox.subscribers(db, i.id)
    await inbox.subscribe(db, i.id, {p.user_id})
    inbox.notify(
        db, p, i, t.workspace_id, "comment", watchers, f"{p.name} commented on {i.identifier}", c.body[:280]
    )
    out = CommentOut.model_validate(c)
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="comment",
        entity_id=c.id,
        action="created",
        changes={"issue_id": i.id},
        data=out,
    )
    return out
