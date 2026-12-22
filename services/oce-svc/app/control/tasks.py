"""Task groups (docs/OCE-API.md#tasks): hand Codex or an agent taskA … taskN that belong to one issue, with
prerequisites between them. features/task_engine.py runs them; here they are made, read and steered."""

import asyncio
import contextlib
import itertools
import json
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select

from ..db import Session
from ..features import notices, task_engine, task_rules, task_work
from ..features import runs as run_api
from ..models import ACTIVE, Run, Space, Task, TaskGroup
from ..models.control import GROUP_DONE, GROUP_LIVE, TASK_DONE, TASK_WAITING
from ..utils import audit, events, models, spaces
from ..utils.crypto import digest
from .auth import Caller, In, within
from .errors import ApiError, conflict, invalid, not_found
from .runs import SSE, Idem, Meta, find, pairs, permit, say, sse, wait
from .schemas import GroupControl, MessageIn, RetryIn, ReviewIn, TaskGroupIn, TasksAdd

router = APIRouter(prefix="/namespaces/{namespace}/task-groups", tags=["tasks"])
read, run = within("read"), within("run")
ASKED = ("key", "title", "agent", "kind", "repository", "sandbox")  # what the authz-svc is told about a task


# ---- what is shown ----
def task_out(t: Task, by_key: dict[str, Task], live: dict[uuid.UUID, str], full: bool = False) -> dict:
    result = dict(t.result or {})
    if not full:
        result.pop("patch", None)
    return {
        "key": t.key, "title": t.title, "kind": t.kind, "agent": t.agent, "status": t.status,
        "depends_on": t.depends_on, "waiting_for": task_rules.waiting_for(t, by_key) if t.status in TASK_WAITING else [],
        "run_if": t.run_if, "priority": t.priority, "review": t.review, "sandbox": t.sandbox,
        "repository": t.repository, "max_attempts": t.max_attempts, "attempt": t.attempt, "failures": t.failures,
        "run_id": str(t.run_id) if t.run_id else None, "run_status": live.get(t.run_id),
        "output": t.output if full else (t.output or "")[:2000], "result": result, "error": t.error,
        "not_before": t.not_before, "started_at": t.started_at, "finished_at": t.finished_at,
        **({"instructions": t.instructions, "feedback": t.feedback} if full else {}),
    }  # fmt: skip


def group_out(space: Space, g: TaskGroup, counts: dict[str, int]) -> dict:
    return {"id": str(g.id), "namespace": space.key, "name": g.name, "status": g.status, "counts": counts,
            "max_parallel": g.max_parallel, "on_failure": g.on_failure, "metadata": g.metadata_,
            "client": g.created_by, "user": g.on_behalf_of, "created_at": g.created_at,
            "finished_at": g.finished_at}  # fmt: skip


async def _open(db, space: Space, group_id: uuid.UUID, lock: bool = False) -> tuple[TaskGroup, list[Task]]:
    if lock:
        g, tasks = await task_engine.load(db, group_id)
    else:
        g = await db.get(TaskGroup, group_id)
        tasks = list(
            (await db.scalars(select(Task).where(Task.group_id == group_id).order_by(Task.position))).all()
        )
    if g is None or g.space_id != space.id:
        raise not_found("task group")
    return g, tasks


def count(tasks: list[Task]) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in tasks:
        out[t.status] = out.get(t.status, 0) + 1
    return out


async def _live(db, tasks: list[Task]) -> dict[uuid.UUID, str]:
    """The status of the runs that go on: `waiting` means a person must decide (GET /runs/{id})."""
    ids = [t.run_id for t in tasks if t.status == "running"]
    return dict((await db.execute(select(Run.id, Run.status).where(Run.id.in_(ids)))).all()) if ids else {}


async def view(space: Space, group_id: uuid.UUID) -> dict:
    async with Session() as db:
        g, tasks = await _open(db, space, group_id)
        by_key, live = {t.key: t for t in tasks}, await _live(db, tasks)
    return {**group_out(space, g, count(tasks)), "context": g.context,
            "tasks": [task_out(t, by_key, live) for t in tasks]}  # fmt: skip


async def view_task(space: Space, group_id: uuid.UUID, key: str) -> dict:
    async with Session() as db:
        _, tasks = await _open(db, space, group_id)
        t = one(tasks, key)
        return task_out(t, {x.key: x for x in tasks}, await _live(db, tasks), full=True)


def one(tasks: list[Task], key: str) -> Task:
    for t in tasks:
        if t.key == key:
            return t
    raise not_found(f"task '{key}'")


# ---- make ----
def rows(group_id: uuid.UUID, tasks: list, first: int) -> list[Task]:
    return [Task(group_id=group_id, position=first + i, status="pending", **t.model_dump())
            for i, t in enumerate(tasks)]  # fmt: skip


async def check_tasks(db, space: Space, new: list, old: list[Task]) -> None:
    most = spaces.limits(space)["max_tasks_per_group"]
    if len(new) + len(old) > most:
        raise ApiError(422, "too_many_tasks", f"a task group of this namespace holds at most {most} tasks",
                       {"limit": most, "tasks": len(new) + len(old)})  # fmt: skip
    try:
        task_rules.check(new, old)
    except task_rules.BadGraph as e:
        raise invalid(str(e)) from None
    if wrong := await task_engine.unknown_parts(db, space, new):
        raise invalid(wrong)


async def ask_first(space: Space, who: Caller, about: TaskGroup | TaskGroupIn, tasks: list, user: str | None,
                    operation: str, feedback: str = "") -> None:  # fmt: skip
    """Before these tasks start, in a new group, added to one, or once more (the first with `feedback`): 409 without an
    OpenAI key (else they would wait for one, unseen), then the authz-svc decides."""
    try:
        models.require_key(await models.workspace_conf(str(space.id)))
    except models.ModelUnavailable as e:
        raise ApiError(503, "unavailable", str(e)) from None
    except models.ModelError as e:
        raise ApiError(409, "openai_not_configured", str(e)) from None
    new = isinstance(about, TaskGroupIn)
    group = {"operation": operation, "metadata": about.metadata if new else about.metadata_,
             "task_group": None if new else str(about.id)}  # fmt: skip
    context = {**group, "name": about.name, "tasks": [{f: getattr(t, f) for f in ASKED} for t in tasks]}
    await permit(space, who, "task_group.create", {"type": "namespace", "id": space.key}, user, context)
    # a task of kind `ask` is a question to an agent: who may not ask it may not do so by way of a task. It is shown
    # everything that the caller makes the agent read (task_work.run_input)
    for some in itertools.batched([t for t in tasks if t.kind == "ask"], 10, strict=False):
        await asyncio.gather(*(
            permit(space, who, "run.start", {"type": "agent", "id": t.agent}, user,
                   {**group, "task": t.key, "title": t.title, "message": t.instructions, "context": about.context,
                    "feedback": feedback if t is tasks[0] else ""}) for t in some))  # fmt: skip


async def room(db, space: Space) -> None:
    """429 when the namespace has all the unfinished groups it may have. Under its lock: one count at a time."""
    most = spaces.limits(space)["max_active_groups"]
    live = await db.scalar(select(func.count()).select_from(TaskGroup).where(
        TaskGroup.space_id == space.id, TaskGroup.status.in_(GROUP_LIVE)))  # fmt: skip
    if live >= most:
        raise ApiError(429, "too_many_groups",
                       f"this namespace has {live} task groups that are not finished: wait for one", {"limit": most})  # fmt: skip


async def create(
    space: Space, body: TaskGroupIn, who: Caller, idem: str | None = None
) -> tuple[uuid.UUID, bool]:
    same = digest(json.dumps(body.model_dump(mode="json"), sort_keys=True))
    key = digest(f"{who.name}:{idem}") if idem else None
    async with Session() as db:
        if key and (old := await _made_before(db, space, key, same)):
            return old, False
        await check_tasks(db, space, body.tasks, [])
    await ask_first(space, who, body, body.tasks, body.user, "create")
    most = spaces.limits(space)["max_parallel_tasks"]
    async with task_engine.alone(space.id) as db:
        if key and (old := await _made_before(db, space, key, same)):
            return old, False
        await room(db, space)
        g = TaskGroup(space_id=space.id, name=body.name, context=body.context, status="running",
                      max_parallel=min(body.max_parallel or most, most),
                      on_failure=body.on_failure, metadata_=body.metadata, idempotency_key=key, request_hash=same,
                      created_by=who.name, on_behalf_of=body.user)  # fmt: skip
        db.add(g)
        await db.flush()
        db.add_all(rows(g.id, body.tasks, 0))
        await db.commit()
        await _done(In(space, who), g.id, "task_group.create",
                    {"name": g.name, "tasks": len(body.tasks), "user": body.user},
                    ("group.created", {"name": g.name, "tasks": [t.key for t in body.tasks]}))  # fmt: skip
    return g.id, True


async def _made_before(db, space: Space, key: str, same: str) -> uuid.UUID | None:
    g = await db.scalar(
        select(TaskGroup).where(TaskGroup.space_id == space.id, TaskGroup.idempotency_key == key)
    )
    if g is not None and g.request_hash != same:
        raise conflict("this Idempotency-Key was used with another request")
    return g.id if g else None


@router.post("", status_code=201, summary="Create a task group; its tasks start at once")
async def create_group(body: TaskGroupIn, response: Response, at: In = Depends(run),
                       idempotency_key: str | None = Idem) -> dict:  # fmt: skip
    """201; 200 with the group of the first call when the Idempotency-Key was used before."""
    group_id, new = await create(at.space, body, at.who, idempotency_key)
    if not new:
        response.status_code = 200
    return await view(at.space, group_id)


# ---- read ----
@router.get("", summary="List task groups, newest first")
async def list_groups(at: In = Depends(read), status: str | None = None, metadata: list[str] = Meta, limit: int = Query(default=50, ge=1, le=200),
                      offset: int = Query(default=0, ge=0)) -> dict:  # fmt: skip
    q = (
        select(TaskGroup)
        .where(TaskGroup.space_id == at.space.id)
        .order_by(TaskGroup.created_at.desc(), TaskGroup.id)
    )
    if status:
        q = q.where(TaskGroup.status == status)
    for name, value in pairs(metadata, "metadata"):
        q = q.where(TaskGroup.metadata_[name].astext == value)
    async with Session() as db:
        groups = (await db.scalars(q.limit(limit).offset(offset))).all()
        n = await db.execute(select(Task.group_id, Task.status, func.count()).where(
            Task.group_id.in_([g.id for g in groups])).group_by(Task.group_id, Task.status))  # fmt: skip
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for gid, st, c in n.all():
        counts.setdefault(gid, {})[st] = c
    return {"items": [group_out(at.space, g, counts.get(g.id, {})) for g in groups]}


@router.get(
    "/{group_id}", summary="One task group with its tasks; wait_s waits for its end, a review or an approval"
)
async def get_group(group_id: uuid.UUID, at: In = Depends(read),
                    wait_s: float = Query(default=0, ge=0, le=600)) -> dict:  # fmt: skip

    async def rests() -> bool:
        async with Session() as db:
            g, tasks = await _open(db, at.space, group_id)
            live = await _live(db, tasks)
        return (
            g.status in GROUP_DONE
            or "waiting" in live.values()
            or any(t.status == "in_review" for t in tasks)
        )

    if wait_s:
        await wait(rests, wait_s)
    return await view(at.space, group_id)


@router.get("/{group_id}/events", summary="A task group's events, live (SSE)", responses=SSE,
            response_class=StreamingResponse)  # fmt: skip
async def group_events(group_id: uuid.UUID, request: Request, at: In = Depends(read),
                       since: int | None = None) -> StreamingResponse:  # fmt: skip
    async with Session() as db:
        await _open(db, at.space, group_id)
    return sse(at.space, group_id, request, since)


@router.get("/{group_id}/tasks/{task}", summary="One task with its whole answer, patch and feedback")
async def get_task(group_id: uuid.UUID, task: str, at: In = Depends(read)) -> dict:
    return await view_task(at.space, group_id, task)


# ---- steer ----
async def _done(
    at: In, group_id: uuid.UUID, action: str, detail: dict, *said: tuple[str, dict], again: bool = False
) -> None:
    """After the commit, still behind the namespace's door so that the scheduler's events come later: the events, the
    audit line, and the scheduler looks at once. `again`: a finished group goes on."""
    if again:
        with contextlib.suppress(Exception):  # Redis down: then the events are not sent either
            await events.reopen(group_id)
    for type_, data in said:
        await events.emit(group_id, type_, data)
    notices.wake()
    await audit.record(at.space.id, at.who.name, action, str(group_id), detail=detail)
    task_engine.wake()


def finished(t: Task) -> tuple[str, dict]:
    return "task.finished", {"task": t.key, "status": t.status, "error": t.error,
                             "run_id": str(t.run_id) if t.run_id else None}  # fmt: skip


async def _go_on(db, space: Space, g: TaskGroup) -> bool:
    """A finished group gets work again (True). It counts as a new one for the limit."""
    if g.status not in GROUP_DONE:
        return False
    if g.status == "canceled":
        raise conflict("the task group was canceled: create a new one")
    await room(db, space)
    g.status, g.finished_at, g.cleaned_at = "running", None, None
    return True


def has_work(g: TaskGroup, start: list[Task], tasks: list[Task]) -> None:
    """409 when one of these tasks could only fail: what it builds on was cleaned up."""
    for t in start:
        if lost := task_work.lost(g, t, tasks):
            raise conflict(f"task '{t.key}' builds on the work of {', '.join(lost)}, which was cleaned up and never "
                           "pushed: create a new task group", {"tasks": lost})  # fmt: skip


async def _ask_again(
    at: In, group_id: uuid.UUID, key: str, user: str | None, operation: str, feedback: str
) -> None:
    """A task that runs once more, with the skipped ones behind it, is work that starts."""
    async with Session() as db:
        g, tasks = await _open(db, at.space, group_id)
    behind = [d for d in task_rules.dependents(tasks, key) if d.status == "skipped"]
    await ask_first(
        at.space, at.who, g, [one(tasks, key), *behind], user or g.on_behalf_of, operation, feedback
    )


@router.post("/{group_id}/control", summary="Pause, resume or cancel a task group")
async def control_group(group_id: uuid.UUID, body: GroupControl, at: In = Depends(run)) -> dict:
    """pause: running tasks go on, nothing new starts. cancel: running tasks are stopped, waiting ones canceled."""
    old, new = {
        "pause": ("running", "paused"),
        "resume": ("paused", "running"),
        "cancel": (None, "canceling"),
    }[body.action]
    async with task_engine.alone(at.space.id) as db:
        g, _ = await _open(db, at.space, group_id, lock=True)
        if g.status != new:
            if g.status not in GROUP_LIVE or g.status == "canceling" or (old and g.status != old):
                raise conflict(f"the task group is {g.status}")
            g.status = new
            await db.commit()
            by = {"by": at.who.name}
            await _done(at, group_id, f"task_group.{body.action}", by, (f"group.{new}", by))
    return await view(at.space, group_id)


@router.post("/{group_id}/tasks", status_code=201, summary="Add tasks to a task group")
async def add_tasks(group_id: uuid.UUID, body: TasksAdd, at: In = Depends(run)) -> dict:
    """New tasks may depend on old ones. A finished group goes on."""
    async with Session() as db:
        g, _ = await _open(db, at.space, group_id)
    await ask_first(at.space, at.who, g, body.tasks, g.on_behalf_of, "add")
    async with task_engine.alone(at.space.id) as db:
        g, tasks = await _open(db, at.space, group_id, lock=True)
        if g.status == "canceling":
            raise conflict("the task group is being canceled")
        await check_tasks(db, at.space, body.tasks, tasks)
        new = rows(g.id, body.tasks, len(tasks))
        has_work(g, new, [*tasks, *new])
        again = await _go_on(db, at.space, g)
        db.add_all(new)
        await db.commit()
        keys = {"tasks": [t.key for t in body.tasks]}
        await _done(at, group_id, "task_group.add", keys, ("tasks.added", keys), again=again)
    return await view(at.space, group_id)


@router.post("/{group_id}/tasks/{task}/review", summary="Approve, send back or reject a task in review")
async def review_task(group_id: uuid.UUID, task: str, body: ReviewIn, at: In = Depends(run)) -> dict:
    """rework runs the task again in the same session with your feedback, as often as it takes."""
    if body.decision == "rework":
        await _ask_again(at, group_id, task, body.user, "rework", body.feedback or "")
    async with task_engine.alone(at.space.id) as db:
        g, tasks = await _open(db, at.space, group_id, lock=True)
        t = one(tasks, task)
        if t.status != "in_review":
            raise conflict(f"task '{task}' is {t.status}, not in_review")
        t.feedback = body.feedback or None
        match body.decision:
            case "approve":
                t.status, t.finished_at = "succeeded", datetime.now(UTC)
            case "reject":
                t.status, t.finished_at, t.error = (
                    "failed",
                    datetime.now(UTC),
                    body.feedback or "rejected in review",
                )
            case "rework":
                t.status, t.not_before = "ready", None
        ended = [finished(t)] if t.status in TASK_DONE else []
        await notices.group_events(db, g, ended)
        await db.commit()
        what = {"task": task, "decision": body.decision, "user": body.user}
        await _done(at, group_id, "task.review", what, ("task.reviewed", what), *ended)
    return await view_task(at.space, group_id, task)


@router.post("/{group_id}/tasks/{task}/retry", summary="Run an ended task again, with what to do better")
async def retry_task(
    group_id: uuid.UUID, task: str, body: RetryIn | None = None, at: In = Depends(run)
) -> dict:
    """Skipped tasks that need it wait for it again. A task whose dependents have run cannot run again. The payload may
    be left out."""
    body = body or RetryIn()
    await _ask_again(at, group_id, task, body.user, "retry", body.feedback or "")
    async with task_engine.alone(at.space.id) as db:
        g, tasks = await _open(db, at.space, group_id, lock=True)
        t = one(tasks, task)
        if t.status not in TASK_DONE:
            raise conflict(f"task '{task}' is {t.status}: only an ended task can run again")
        after = task_rules.dependents(tasks, task)
        if ran := [d.key for d in after if d.attempt and d.status not in (*TASK_WAITING, "skipped")]:
            raise conflict(f"tasks that build on '{task}' have started: {', '.join(ran)}", {"tasks": ran})
        has_work(g, [t, *(d for d in after if d.status == "skipped")], tasks)
        again = await _go_on(db, at.space, g)
        t.feedback = body.feedback or (
            task_work.again(t.feedback, t.error) if t.error and t.attempt else None
        )
        for x in [t, *(d for d in after if d.status == "skipped")]:
            x.status, x.failures, x.error, x.finished_at, x.not_before = "pending", 0, None, None, None
        await db.commit()
        what = {"task": task, "user": body.user}
        await _done(at, group_id, "task.retry", what, ("task.retry", what), again=again)
    return await view_task(at.space, group_id, task)


@router.post("/{group_id}/tasks/{task}/cancel", summary="Cancel one task; tasks that need it are skipped")
async def cancel_task(group_id: uuid.UUID, task: str, at: In = Depends(run)) -> dict:
    what = {"task": task, "status": "canceled"}
    async with task_engine.alone(at.space.id) as db:
        _, tasks = await _open(db, at.space, group_id, lock=True)
        t = one(tasks, task)
        if t.status in TASK_DONE:
            raise conflict(f"task '{task}' is {t.status}")
        await task_engine.adopt(db, [t])
        running = t.run_id if t.status == "running" else None
        if running is None:
            t.status, t.finished_at, t.error = "canceled", datetime.now(UTC), f"canceled by {at.who.name}"
        await db.commit()
        if running is None:
            await _done(at, group_id, "task.cancel", what, finished(t))
    if running:  # the scheduler writes the end of the task when its run has stopped
        await run_api.runs_control(str(running), "stop", at.who.name)
        await wait(lambda: _ended(running), 10)
        await _done(at, group_id, "task.cancel", what, ("task.canceling", what))
    return await view_task(at.space, group_id, task)


async def _ended(run_id: uuid.UUID) -> bool:
    async with Session() as db:
        return (await db.scalar(select(Run.status).where(Run.id == run_id))) not in ACTIVE


@router.post("/{group_id}/tasks/{task}/message", summary="Say something to a running task")
async def message_task(group_id: uuid.UUID, task: str, body: MessageIn, at: In = Depends(run)) -> dict:
    async with Session() as db:
        _, tasks = await _open(db, at.space, group_id)
    t = one(tasks, task)
    if t.status != "running":
        raise conflict(f"task '{task}' is {t.status}: use review (rework) or retry to give feedback")
    await say(at, await find(at.space, t.run_id), body)
    return await view_task(at.space, group_id, task)
