"""The task scheduler (R91, docs/OCE-API.md#tasks). OpenClaw Enterprise has none: its automations are timers for
single prompts. This loop moves every live task group on: it collects ended runs, skips what can never run, starts
everything that may run, in parallel up to the limits, and ends the group.

Safe with several oce-svc instances and at any crash: Postgres holds the whole state. One instance at a time works on
a namespace (an advisory lock for the length of one transaction), and the id of a task's n-th run follows from the
task and n, so a start that was cut off is found again (`adopt`) instead of made twice. The API changes groups under
the same lock (`alone`) and then calls `wake`.
"""

import asyncio
import contextlib
import logging
import secrets
import shutil
import uuid
import weakref
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from doublea_common.jsonrpc import RpcError
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import Session
from ..models import ACTIVE, Agent, HarnessProfile, Resource, Run, Space, Task, TaskGroup
from ..models.control import GROUP_DONE, GROUP_LIVE, TASK_WAITING
from ..runners import disk
from ..utils import events, spaces
from . import notices, runs, task_rules, task_work

log = logging.getLogger("oce.tasks")
DEFAULT_SANDBOX = "code-auto"  # app/seeds.py
# a start that could not happen now (OpenAI not configured, database busy) is tried again after this
LATER_S = 30
GIVE_UP_S = 3600  # a task whose runs never reach its agent waits this long in all
TRY_AGAIN = (-32009, -32012, -32013)  # thread busy, OpenAI not configured, settings not readable
CLEAN_EVERY_S = 600
_wake = asyncio.Event()
_doors: weakref.WeakValueDictionary[uuid.UUID, asyncio.Lock] = weakref.WeakValueDictionary()


def wake() -> None:
    """Something changed in this process: look now, not at the next tick."""
    _wake.set()


def lock_key(space_id: uuid.UUID) -> int:
    return int.from_bytes(space_id.bytes[-8:], signed=True)


def door(space_id: uuid.UUID) -> asyncio.Lock:
    """One writer of a namespace's groups at a time in this process. The others wait here, where they hold no database
    connection: waiting for the advisory lock they would hold one each, and leave none for the writer itself. It also
    keeps events in the order of the changes."""
    return _doors.setdefault(space_id, asyncio.Lock())


@contextlib.asynccontextmanager
async def alone(space_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
    """A session with the namespace's lock, until its commit. Do not open another session before that: when many
    namespaces did so at once, all would wait for a connection that none gives back."""
    try:
        async with door(space_id), Session() as db:
            await db.execute(select(func.pg_advisory_xact_lock(lock_key(space_id))))
            db.info["space"] = space_id
            yield db
    finally:
        wake()  # the scheduler left this namespace out meanwhile (`advance`)


def run_id_of(task_id: uuid.UUID, attempt: int) -> uuid.UUID:
    return uuid.uuid5(task_id, str(attempt))


def started(t: Task, run_id: uuid.UUID, now: datetime) -> None:
    t.status, t.attempt, t.run_id, t.not_before = "running", t.attempt + 1, run_id, None
    t.started_at, t.finished_at, t.error = t.started_at or now, None, None


async def adopt(db: AsyncSession, tasks: list[Task]) -> list[Task]:
    """Waiting tasks whose next run exists: the step that made it was cut off before its own commit. They run, so a
    cancel must stop them and not only their row."""
    waiting = {run_id_of(t.id, t.attempt + 1): t for t in tasks if t.status in TASK_WAITING}
    if not waiting:
        return []
    found = (await db.scalars(select(Run.id).where(Run.id.in_(waiting)))).all()
    for run_id in found:
        started(waiting[run_id], run_id, datetime.now(UTC))
    return [waiting[run_id] for run_id in found]


class Step:
    """One look at one group, inside one transaction. Events and stops go out after the commit."""

    def __init__(self, db: AsyncSession, space: Space, group: TaskGroup, tasks: list[Task]):
        self.db, self.space, self.group, self.tasks = db, space, group, tasks
        self.now = datetime.now(UTC)
        self.events: list[tuple[str, dict]] = []
        self.stop: list[uuid.UUID] = []

    def say(self, type_: str, **data) -> None:
        self.events.append((type_, data))

    def end(self, t: Task, status: str, error: str | None = None) -> None:
        t.status, t.finished_at, t.not_before = status, self.now, None
        if status != "succeeded":
            t.error = error
        run_id = str(t.run_id) if t.run_id else None
        self.say("task.finished", task=t.key, status=status, error=error, run_id=run_id)

    # ---- running → … ----
    async def collect(self) -> None:
        live = {t.run_id: t for t in self.tasks if t.status == "running"}
        if not live:
            return
        rows = {r.id: r for r in (await self.db.scalars(select(Run).where(Run.id.in_(live)))).all()}
        for run_id, t in live.items():
            run = rows.get(run_id)
            if run is None:
                self.end(t, "failed", "its run is gone")
            elif run.status not in ACTIVE:
                self.settle(t, run)

    def later(self, t: Task, run: Run) -> None:
        """After a run that was refused before its agent got anything (no free slot, OpenClaw Enterprise away): that is
        no failure, so the task waits and tries again, until it has waited GIVE_UP_S in all."""
        took = run.finished_at - (run.started_at or run.created_at)
        waited = (t.result or {}).get("waited_s", 0) + int(took.total_seconds())
        if waited >= GIVE_UP_S:
            self.end(t, "failed", f"gave up after {waited // 60} minutes: {run.error}")
            return
        wait_s = min(max(LATER_S, waited // 4), task_rules.BACKOFF_MAX_S)
        t.status, t.error, t.not_before = "ready", run.error, self.now + timedelta(seconds=wait_s)
        t.result = {**(t.result or {}), "waited_s": waited + wait_s}  # the last attempt's stays with it
        self.say("task.retrying", task=t.key, error=run.error, failures=t.failures, in_s=wait_s)

    def settle(self, t: Task, run: Run) -> None:
        if (run.result or {}).get("refused") and self.group.status != "canceling":
            self.later(t, run)
            return
        t.output, t.result = run.output or "", run.result or {}
        if run.status == "succeeded":
            t.error = None
            if t.review == "person" and self.group.status != "canceling":
                t.status = "in_review"
                self.say("task.review_needed", task=t.key, run_id=str(run.id), output=t.output[:4000])
            else:
                self.end(t, "succeeded")
        elif run.status == "canceled" or self.group.status == "canceling":
            self.end(t, "canceled", run.error)
        else:
            t.failures += 1
            if t.failures >= t.max_attempts:
                self.end(t, "failed", run.error)
                return
            wait_s = task_rules.backoff_s(t.failures)
            t.status, t.error = "ready", run.error
            t.not_before = self.now + timedelta(seconds=wait_s)
            t.feedback = task_work.again(t.feedback, run.error)
            self.say("task.retrying", task=t.key, error=run.error, failures=t.failures, in_s=wait_s)

    # ---- waiting → … ----
    def skip(self) -> None:
        for key, why in task_rules.skips(self.tasks, self.group.on_failure).items():
            self.end(next(t for t in self.tasks if t.key == key), "skipped", why)
        if self.group.on_failure == "stop_all" and any(t.status == "failed" for t in self.tasks):
            self.stop += [t.run_id for t in self.tasks if t.status == "running"]
            for t in self.tasks:
                if t.status == "in_review":
                    self.end(t, "canceled", "another task failed (on_failure: stop_all)")

    def cancel(self) -> None:
        self.stop += [t.run_id for t in self.tasks if t.status == "running"]
        for t in self.tasks:
            if t.status in TASK_WAITING or t.status == "in_review":
                self.end(t, "canceled", "the task group was canceled")

    async def start_ready(self) -> None:
        free = task_rules.ready(self.tasks)
        for t in free:
            t.status = "ready"
        if self.group.status != "running" or not free:
            return
        mine = sum(t.status == "running" for t in self.tasks)
        await self.db.flush()
        everywhere = await self.db.scalar(
            select(func.count()).select_from(Task).join(TaskGroup, TaskGroup.id == Task.group_id)
            .where(TaskGroup.space_id == self.space.id, Task.status == "running")
        )  # fmt: skip
        places = min(self.group.max_parallel - mine,
                     spaces.limits(self.space)["max_parallel_tasks"] - (everywhere or 0))  # fmt: skip
        for t in task_rules.due(free, self.now):
            if places <= 0:
                return
            places -= await self.start(t)

    async def start(self, t: Task) -> bool:
        run_id = run_id_of(t.id, t.attempt + 1)
        if t.not_before is None:  # new, or a person started it again: it has not waited yet
            t.result = {key: v for key, v in (t.result or {}).items() if key != "waited_s"}
        try:
            await runs.runs_start(await self.request(t, run_id))
        except RpcError as e:
            why = e.message.replace(spaces.stored(self.space.id, ""), "")  # the keys as the client knows them
            if e.code in TRY_AGAIN:
                t.error, t.not_before = why, self.now + timedelta(seconds=LATER_S)
            else:
                self.end(t, "failed", why)
            return False
        started(t, run_id, self.now)
        self.say_started(t)
        return True

    def say_started(self, t: Task) -> None:
        self.say("task.started", task=t.key, run_id=str(t.run_id), attempt=t.attempt)

    async def request(self, t: Task, run_id: uuid.UUID) -> runs.RunStart:
        g, space = self.group, self.space
        key = spaces.stored(space.id, t.agent)
        own = spaces.stored(space.id, t.sandbox) if t.sandbox else None
        if own and await self.db.get(HarnessProfile, own) is None:
            own = None  # `code-auto` by name, the installation's
        trigger = {
            "client": g.created_by, "user": g.on_behalf_of, "by": f"{g.created_by}/{g.on_behalf_of or ''}",
            "task_group": str(g.id), "task": t.key, "metadata": g.metadata_, "conversation": f"task:{t.id}",
        }  # fmt: skip
        if t.kind == "code":
            trigger |= {"thread": str(t.id), "thread_label": f"{g.id.hex[-8:]}-{t.key}", "repository": t.repository,
                        "before": task_work.before(g, t, self.tasks)}  # fmt: skip
        return runs.RunStart(
            run_id=run_id, workspace_id=space.id, agent_key=key, agent_user_id=uuid.uuid5(space.id, key),
            kind="code" if t.kind == "code" else "chat", input=task_work.run_input(g, t, self.tasks),
            trigger=trigger, rules={}, run_token=secrets.token_urlsafe(32),
            harness_key=(own or DEFAULT_SANDBOX) if t.kind == "code" else None,
        )  # fmt: skip

    def finish(self) -> None:
        if status := task_rules.outcome(self.tasks, self.group.status == "canceling"):
            self.group.status, self.group.finished_at = status, self.now
            counts: dict[str, int] = {}
            for t in self.tasks:
                counts[t.status] = counts.get(t.status, 0) + 1
            self.say("group.finished", status=status, counts=counts)

    async def run(self) -> None:
        for t in await adopt(self.db, self.tasks):
            self.say_started(t)
        await self.collect()
        if self.group.status == "canceling":
            self.cancel()
        else:
            self.skip()
            await self.start_ready()
            self.skip()  # a start can fail for good (its agent was deleted)
        self.finish()


async def load(db: AsyncSession, group_id: uuid.UUID) -> tuple[TaskGroup | None, list[Task]]:
    """The group and its tasks, locked until the transaction ends. The caller has the namespace's lock (`info`), so only
    `_clean` can have the group: that can take minutes, and nobody waits for it. A group of another namespace is not
    found, and not locked: its own scheduler may be at it."""
    q = select(TaskGroup).where(TaskGroup.id == group_id, TaskGroup.space_id == db.info["space"])
    try:
        g = await db.scalar(q.with_for_update(nowait=True))
    except DBAPIError as e:
        if getattr(e.orig, "sqlstate", None) != "55P03":  # lock_not_available
            raise
        raise RpcError(
            -32009, "the task group's checkouts are being cleaned up: try again in a minute"
        ) from None
    if g is None:
        return None, []
    q = select(Task).where(Task.group_id == group_id).order_by(Task.position).with_for_update()
    return g, list((await db.scalars(q)).all())


async def advance(group_id: uuid.UUID, space_id: uuid.UUID) -> None:
    if door(space_id).locked():
        return  # a call is at it, and wakes the loop when it is done: the other namespaces do not wait for it
    async with door(space_id):
        async with Session() as db:
            if not await db.scalar(select(func.pg_try_advisory_xact_lock(lock_key(space_id)))):
                return  # another instance is at it
            db.info["space"] = space_id
            space = await db.get(Space, space_id)
            group, tasks = await load(db, group_id)
            if space is None or group is None or group.status not in GROUP_LIVE:
                return
            step = Step(db, space, group, tasks)
            await step.run()
            await notices.group_events(db, group, step.events)
            await db.commit()
        notices.wake()
        for type_, data in step.events:
            await events.emit(group_id, type_, data)
    for run_id in step.stop:
        with contextlib.suppress(RpcError):  # it ended in this moment
            await runs.runs_control(str(run_id), "stop", "task scheduler")


async def tick() -> None:
    async with Session() as db:
        q = select(TaskGroup.id, TaskGroup.space_id).where(TaskGroup.status.in_(GROUP_LIVE))
        live = (await db.execute(q.order_by(TaskGroup.created_at, TaskGroup.id))).all()
    for group_id, space_id in live:
        try:
            await advance(group_id, space_id)
        except Exception:  # noqa: BLE001  (one group's trouble is not the others')
            log.exception("task group %s", group_id)


async def clean() -> None:
    """Delete the work folders of groups that ended OCE_TASK_KEEP_DAYS ago, and of the oldest ones when the volume gets
    full. Branches and results stay."""
    await _clean(datetime.now(UTC) - timedelta(days=settings().oce_task_keep_days), 50)
    while await disk.crowded():
        if not await _clean(datetime.now(UTC) - timedelta(minutes=10), 5):
            log.warning("the volume of the checkouts is nearly full, and no finished work is left to delete")
            break


async def _clean(old: datetime, most: int) -> int:
    """How many groups were cleaned: first those that nobody will open again for a retry. One at a time: who opens
    that one again meanwhile gets 409 (`load`)."""
    q = select(TaskGroup).where(TaskGroup.status.in_(GROUP_DONE), TaskGroup.finished_at < old, TaskGroup.cleaned_at.is_(None))  # fmt: skip
    for done in range(most):
        async with Session() as db:
            first = q.order_by(TaskGroup.status == "failed", TaskGroup.finished_at).limit(1)
            g = await db.scalar(first.with_for_update(skip_locked=True))
            if g is None:
                return done
            for task_id in (await db.scalars(select(Task.id).where(Task.group_id == g.id))).all():
                await asyncio.to_thread(
                    shutil.rmtree, task_work.folder(g.space_id, task_id), ignore_errors=True
                )
            g.cleaned_at = datetime.now(UTC)
            await db.commit()
    return most


async def _cleaner() -> None:
    while True:
        try:
            await clean()
        except Exception as e:  # noqa: BLE001  (Postgres down: the next time tries again)
            log.warning("cleaning the work folders: %s: %s", type(e).__name__, e)
        await asyncio.sleep(CLEAN_EVERY_S)


async def loop() -> None:
    cleaner = asyncio.create_task(_cleaner())  # beside the ticks: to delete a large checkout can take minutes
    try:
        while True:
            _wake.clear()
            try:
                await tick()
            except Exception as e:  # noqa: BLE001  (Postgres down: the next tick tries again)
                log.warning("task scheduler: %s: %s", type(e).__name__, e)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(_wake.wait(), settings().oce_task_tick_s)
    finally:
        cleaner.cancel()


async def unknown_parts(db: AsyncSession, space: Space, tasks: list) -> str | None:
    """The first agent, sandbox or repository that a new task names and the namespace does not have."""
    stored = {spaces.stored(space.id, t.agent): t.agent for t in tasks}
    q = select(Agent.key).where(
        Agent.key.in_(stored), Agent.status == "active", Agent.workspace_id == space.id
    )
    have = set((await db.scalars(q)).all())
    if missing := sorted(name for key, name in stored.items() if key not in have):
        return f"unknown agents: {', '.join(missing)}"
    boxes = {t.sandbox for t in tasks if t.sandbox and t.sandbox != DEFAULT_SANDBOX}
    own = {spaces.stored(space.id, b): b for b in boxes}
    q = select(HarnessProfile.key).where(HarnessProfile.key.in_(own))
    have = set((await db.scalars(q)).all())
    if missing := sorted(name for key, name in own.items() if key not in have):
        return f"unknown sandboxes: {', '.join(missing)}"
    repos = {t.repository for t in tasks if t.repository}
    q = select(Resource.key).where(Resource.space_id == space.id, Resource.kind == "repository")
    if missing := sorted(repos - set((await db.scalars(q)).all())):
        return f"unknown repositories: {', '.join(missing)}"
    return None
