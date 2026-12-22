"""What is told to people and services without being asked (R92, docs/OCE-API.md#proactive).

`add` stores one delivery for each channel, in the caller's transaction: what happened and the message about it are kept
together or not at all. features/delivery.py sends them.

- `message`: an agent's own words, from the tool `notify` or the answer of a schedule. It goes to the channels named.
- The other types go to every channel that lists them in `events`.
"""

import asyncio
import contextlib
import functools
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import Session
from ..models import Delivery, Resource, Run, Space, TaskGroup
from ..utils import spaces
from ..utils.redact import Redactor

log = logging.getLogger("oce.notices")
EVENTS = ("approval.needed", "task.review_needed", "task.finished", "group.finished", "run.finished")
MAX_TEXT = 20_000
MOST_PER_RUN = 10  # messages that one run may send with `notify`
_wake = asyncio.Event()


def wake() -> None:
    """There may be something to send: look now, not at the next tick."""
    _wake.set()


async def wait(timeout_s: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(_wake.wait(), timeout_s)
    _wake.clear()


def beside[**P](tell: Callable[P, Awaitable[None]]) -> Callable[P, Awaitable[None]]:
    """In a savepoint: when the message cannot be stored, what it tells is stored all the same."""

    @functools.wraps(tell)
    async def call(db: AsyncSession, *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            async with db.begin_nested():
                await tell(db, *args, **kwargs)
        except Exception as e:  # noqa: BLE001
            log.warning("%s: %s", tell.__name__, type(e).__name__)

    return call


async def add(db: AsyncSession, space_id: uuid.UUID, type_: str, data: dict[str, Any],
              channels: list[str] | None = None) -> int:  # fmt: skip
    """How many channels get it. Call `wake` after the commit."""
    if channels is None:
        q = select(Resource.key, Resource.spec).where(
            Resource.space_id == space_id, Resource.kind == "channel"
        )
        channels = [key for key, spec in (await db.execute(q)).all() if type_ in (spec.get("events") or [])]
    clean = Redactor().value(data)
    db.add_all(
        Delivery(space_id=space_id, channel=c, type=type_, data=clean) for c in dict.fromkeys(channels)
    )
    return len(channels)


def about(trigger: dict | None) -> dict[str, Any]:
    """What a run belongs to, for whoever gets the message."""
    t = trigger or {}
    return {"user": t.get("user"), "conversation": t.get("conversation") if not t.get("task_group") else None,
            "schedule": t.get("schedule"), "task_group": t.get("task_group"), "task": t.get("task"),
            "metadata": t.get("metadata") or {}}  # fmt: skip


@beside
async def run_ended(db: AsyncSession, run_id: uuid.UUID) -> None:
    """A question ended. Not told here: a task's run (the task goes on with a retry, a review, or its own end) and a
    schedule's (control/timer.py sends its answer)."""
    run = await db.get(Run, run_id)
    if run is None or (run.trigger or {}).get("task_group") or (run.trigger or {}).get("schedule"):
        return
    space = await db.get(Space, run.workspace_id)
    if space is None:  # a DoubleA workspace: work-svc tells its people
        return
    await add(db, space.id, "run.finished", {
        "run_id": str(run.id), "agent": spaces.shown(space.id, run.agent_key), "status": run.status,
        "output": (run.output or "")[:MAX_TEXT], "error": run.error, **about(run.trigger)})  # fmt: skip


@beside
async def approval_needed(db: AsyncSession, ctx, approval_id: str, kind: str, summary: str) -> None:
    """`ctx`: the RunContext of a run that waits for a person."""
    if ctx.space is None:
        return
    await add(db, ctx.space.id, "approval.needed", {
        "run_id": str(ctx.run_id), "approval_id": approval_id, "kind": kind, "summary": ctx.redactor.text(summary)[:MAX_TEXT],
        "agent": spaces.shown(ctx.space.id, ctx.agent["key"]), **about(ctx.trigger)})  # fmt: skip


@beside
async def group_events(db: AsyncSession, group: TaskGroup, said: list[tuple[str, dict]]) -> None:
    """Those of a task group's events that channels can get."""
    for type_, data in said:
        if type_ in EVENTS:
            await add(db, group.space_id, type_, {
                "task_group": str(group.id), "name": group.name, "user": group.on_behalf_of,
                "metadata": group.metadata_ or {}, **data})  # fmt: skip


# ---- the tool ----
async def tool(space: Space, agent: dict):
    """`notify`, for an agent that may use it, when the namespace has a channel."""
    from .tools import ToolSpec, obj  # lazy: tools.py imports this module

    if not (channels := [c.key for c in await spaces.resources(space.id, "channel")]):
        return None

    async def call(c, args: dict) -> dict:
        text, channel = str(args["text"]).strip(), args["channel"]
        if channel not in channels:
            return {"error": f"unknown channel; there are: {', '.join(channels)}"}
        if not text or len(text) > MAX_TEXT:
            return {"error": f"text must have 1 to {MAX_TEXT} characters"}
        if c.notices >= MOST_PER_RUN:
            return {"error": f"you have sent {MOST_PER_RUN} messages: put the rest into your answer"}
        c.notices += 1
        async with Session() as db:
            await add(db, space.id, "message", {
                "agent": spaces.shown(space.id, agent["key"]), "name": agent["name"], "text": text,
                "run_id": str(c.run_id), **about(c.trigger)}, [channel])  # fmt: skip
            await db.commit()
        wake()
        return {"ok": True, "note": "it is on its way; the person cannot answer you there"}

    return ToolSpec("notify", "Send a message to people now, before they ask. Use it only for what they must know: a "
                    "problem, a result they wait for, a decision they have to take.",
                    obj(["channel", "text"], channel={"type": "string", "enum": channels},
                        text={"type": "string", "description": "short, complete without this conversation"}),
                    ("tool", "notify"), call)  # fmt: skip
