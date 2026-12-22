"""`runs.*` JSON-RPC (R35, R55): start, read, list, live control, approvals, wait. docs/runs.md.

work-svc calls these after its Cedar checks; it mints the run id and the run token. Control calls may land on any
oce-svc instance: they go over Redis pub/sub to the instance that runs the run. The id stays internal: people see
the run's `number` ("Run #12", per workspace, R79), and `runs.by_number` finds a run from it.
"""

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime
from typing import Literal

from doublea_common.jsonrpc import RpcError
from pydantic import BaseModel, Field
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import scheduler
from ..config import settings
from ..db import Session
from ..models import ACTIVE, Agent, Approval, HarnessProfile, Run, RunCounter
from ..runners.base import publish
from ..utils import events, models
from ..utils.redis import k, redis
from .execute import as_dict
from .rpc import not_found, rpc
lazy from . import notices

KINDS = ("chat", "propose", "plan", "code")
CODE_HARNESS = "code-sandboxed"


class RunStart(BaseModel):
    run_id: uuid.UUID  # minted by work-svc, also inside the run token
    workspace_id: uuid.UUID
    agent_key: str
    agent_user_id: uuid.UUID
    kind: Literal["chat", "propose", "plan", "code"]
    input: dict = {}
    trigger: dict = (
        {}
    )  # user_id, issue_id, issue_identifier, task_id, project_id, repository_id, conversation
    rules: dict  # Cedar's answer (R24); required
    run_token: str = Field(min_length=20)
    harness_key: str | None = None  # default: the agent's; code runs: code-sandboxed


def out(run: Run) -> dict:
    return as_dict(run)


async def next_number(db: AsyncSession, workspace_id: uuid.UUID) -> int:
    """The workspace's next run number (R79). The upsert locks the counter row until commit, so two starts never
    get the same number; a rolled-back start gives its number back, a committed one keeps it for good."""
    bump = (
        insert(RunCounter)
        .values(workspace_id=workspace_id, last_number=1)
        .on_conflict_do_update(
            index_elements=[RunCounter.workspace_id], set_={"last_number": RunCounter.last_number + 1}
        )
        .returning(RunCounter.last_number)
    )
    return (await db.execute(bump)).scalar_one()


async def _run(run_id: str | uuid.UUID) -> Run:
    async with Session() as db:
        run = await db.get(Run, uuid.UUID(str(run_id)))
    if run is None:
        raise not_found("run")
    return run


@rpc.method("runs.start")
async def runs_start(body: RunStart) -> dict:
    if body.kind == "chat" and not str(body.input.get("message") or "").strip():
        raise RpcError(-32602, "chat runs need input.message")
    async with Session() as db:
        agent = await db.get(Agent, body.agent_key)
        if agent is None or agent.status != "active":
            raise not_found(f"active agent '{body.agent_key}'")
        if agent.workspace_id is None:  # saved before agents had a home workspace (R90)
            raise RpcError(-32009, f"agent '{agent.key}' has no workspace yet: save the agent again")
        if str(agent.workspace_id) != str(body.workspace_id):
            raise RpcError(-32009, f"agent '{agent.key}' belongs to another workspace")
        hkey = body.harness_key or (CODE_HARNESS if body.kind == "code" else agent.harness_key)
        harness = await db.get(HarnessProfile, hkey)
        if harness is None:
            raise not_found(f"harness '{hkey}'")
        if body.kind == "code" and harness.runner != "codex":
            raise RpcError(-32602, f"harness '{hkey}' cannot run code (runner {harness.runner})")
        if body.kind != "code" and harness.runner == "codex":
            harness = await db.get(HarnessProfile, "plan-safe" if body.kind != "chat" else "chat-safe")
        if await db.get(Run, body.run_id):
            raise RpcError(-32009, "run id already used")
        if body.kind == "code" and (thread := str(body.trigger.get("thread") or "")):
            busy = await db.scalar(select(Run.id).where(
                Run.workspace_id == body.workspace_id, Run.kind == "code", Run.status.in_(ACTIVE),
                Run.trigger["thread"].as_string() == thread).limit(1))  # fmt: skip
            # one Codex session per task thread (R87): work-svc sends the message into that run instead
            if busy:
                raise RpcError(-32009, "this task's Codex thread is busy", {"run_id": str(busy)})
        await db.commit()  # gives the connection back: the next line may need one, and all may be waiting for a second
        conf = await models.workspace_conf(str(body.workspace_id))  # refuse now, not in the queue (R59)
        models.require_key(conf)
        # a model must be enabled; which one runs is decided at run time (runner oce: the agent's own, R90)
        models.pick(conf, body.input.get("model") or agent.model or harness.model, body.input.get("effort"))
        number = await next_number(db, body.workspace_id)
        run = Run(id=body.run_id, workspace_id=body.workspace_id, number=number, agent_key=agent.key,
                  agent_user_id=body.agent_user_id, kind=body.kind, status="queued", trigger=body.trigger,
                  input=body.input, rules=body.rules, harness_key=harness.key, runner=harness.runner)  # fmt: skip
        db.add(run)
        await db.commit()
    await redis().hset(k("run", run.id, "secrets"), mapping={"run_token": body.run_token})
    await redis().expire(k("run", run.id, "secrets"), settings().run_token_ttl_s)
    await events.emit(run.id, "run.queued", {"agent": agent.key, "kind": body.kind, "runner": harness.runner})
    await scheduler.enqueue(run)
    return {"run_id": str(run.id), "number": run.number, "status": "queued", "runner": harness.runner}


async def _detail(run: Run) -> dict:
    async with Session() as db:
        pend = await db.execute(
            select(Approval).where(Approval.run_id == run.id, Approval.status == "pending")
        )
        approvals = [as_dict(a) for a in pend.scalars()]
    return {**out(run), "approvals": approvals}


@rpc.method("runs.get")
async def runs_get(run_id: str) -> dict:
    return await _detail(await _run(run_id))


@rpc.method("runs.by_number")
async def runs_by_number(workspace_id: str, number: int) -> dict:
    """`runs.get` by the public number, inside one workspace (the drawer's `?run=12`, R79)."""
    async with Session() as db:
        run = await db.scalar(
            select(Run).where(Run.workspace_id == uuid.UUID(workspace_id), Run.number == number)
        )
    if run is None:
        raise not_found("run")
    return await _detail(run)


@rpc.method("runs.list")
async def runs_list(workspace_id: str, issue_id: str | None = None, agent_key: str | None = None,
                    status: str | None = None, limit: int = 50, offset: int = 0,
                    viewer: str | None = None, thread: str | None = None) -> list[dict]:  # fmt: skip
    """Newest first. `viewer`: runs without an issue (private chats) only if this user started them. `thread`: the
    runs of one task's Codex thread (R87)."""
    q = select(Run).where(Run.workspace_id == uuid.UUID(workspace_id)).order_by(Run.created_at.desc(), Run.id)
    if viewer:
        q = q.where(
            or_(Run.trigger["issue_id"].as_string().is_not(None), Run.trigger["by"].as_string() == viewer)
        )
    if status:
        q = q.where(Run.status == status)
    if agent_key:
        q = q.where(Run.agent_key == agent_key)
    if issue_id:
        q = q.where(Run.trigger["issue_id"].as_string() == issue_id)
    if thread:
        q = q.where(Run.trigger["thread"].as_string() == thread)
    async with Session() as db:
        rows = (await db.execute(q.limit(min(max(limit, 1), 200)).offset(max(offset, 0)))).scalars()
        return [{**out(r), "output": (r.output or "")[:500]} for r in rows]


async def _finish_queued(run: Run, by: str | None) -> dict | None:
    """Cancel a run that has not started. None: a worker claimed it in this moment (features/execute._claim), so
    the stop must go to that worker instead; both sides change the status only while it is still `queued`."""
    async with Session() as db:
        res = await db.execute(
            update(Run).where(Run.id == run.id, Run.status == "queued")
            .values(status="canceled", error="canceled before start", finished_at=datetime.now(UTC))
        )  # fmt: skip
        if res.rowcount:
            await notices.run_ended(db, run.id)
        await db.commit()
    if not res.rowcount:
        return None
    notices.wake()
    # it stays in the queue: the worker that gets it sees that it is over, and wakes the next one
    await events.emit(
        run.id, "run.finished", {"status": "canceled", "error": "canceled before start", "by": by}
    )
    return {"run_id": str(run.id), "status": "canceled"}


@rpc.method("runs.control")
async def runs_control(
    run_id: str, action: Literal["stop", "pause", "resume"], by: str | None = None
) -> dict:
    """Stop, pause or resume a run (R55)."""
    run = await _run(run_id)
    if run.status not in ACTIVE:
        raise RpcError(-32009, f"run is {run.status}")
    if run.status == "queued":
        if action != "stop":
            raise RpcError(-32009, "run has not started yet")
        if done := await _finish_queued(run, by):
            return done
    if not await publish(run.id, {"type": action, "by": by}):
        raise RpcError(-32010, "no oce-svc instance is running this run (lost lease)")
    return {"run_id": run_id, "sent": action}


@rpc.method("runs.cancel")
async def runs_cancel(run_id: str, by: str | None = None) -> dict:
    return await runs_control(run_id, "stop", by)


@rpc.method("runs.message")
async def runs_message(run_id: str, text: str, by: str | None = None) -> dict:
    """Send a message into the live thread: Codex steers the running turn (R55)."""
    run = await _run(run_id)
    if run.status not in ("running", "waiting", "paused"):
        raise RpcError(-32009, f"run is {run.status}")
    if not text.strip():
        raise RpcError(-32602, "empty message")
    if not await publish(run.id, {"type": "message", "text": text[:20_000], "by": by}):
        raise RpcError(-32010, "no oce-svc instance is running this run (lost lease)")
    return {"run_id": run_id, "sent": "message"}


@rpc.method("runs.approve")
async def runs_approve(run_id: str, approval_id: str,
                       decision: Literal["accept", "acceptForSession", "decline", "cancel"],
                       by: str | None = None, ends: bool = False) -> dict:  # fmt: skip
    """`ends`: the run ends with this decision. In one message, or a quick run goes on before the stop comes."""
    async with Session() as db:
        a = await db.get(Approval, uuid.UUID(approval_id))
        if a is None or str(a.run_id) != run_id:
            raise not_found("approval")
        if a.status != "pending":
            raise RpcError(-32009, f"approval is {a.status}")
        a.decided_by = by
        await db.commit()
    if not await publish(
        run_id, {"type": "approval", "approval_id": approval_id, "decision": decision, "by": by, "ends": ends}
    ):
        raise RpcError(-32010, "no oce-svc instance is running this run (lost lease)")
    return {"approval_id": approval_id, "decision": decision}


@rpc.method("runs.events")
async def runs_events(run_id: str, since: int = 0) -> list[dict]:
    await _run(run_id)
    return await events.since(uuid.UUID(run_id), since)


@rpc.method("runs.wait")
async def runs_wait(run_id: str, timeout_s: float = 120) -> dict:
    """Block until the run finishes (used for short runs such as task proposals)."""
    rid = uuid.UUID(run_id)
    await _run(rid)

    async def until_done() -> None:
        async for ev in events.follow(rid, 0, block_ms=5000):
            if ev and ev["type"] == "run.finished":
                return

    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(until_done(), min(timeout_s, 600))
    return await runs_get(run_id)
