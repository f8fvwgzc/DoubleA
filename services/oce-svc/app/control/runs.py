"""Runs (docs/OCE-API.md#runs): ask an agent, read a run, steer it, decide its approvals, follow its events.

A run is one piece of work of one agent. `ask` starts one in the agent's OpenClaw Enterprise session; the task
scheduler starts the others (features/task_engine.py). Both are rows of `oce.runs`.
"""

import asyncio
import contextlib
import json
import logging
import secrets
import uuid

from doublea_common.jsonrpc import RpcError
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import Session
from ..features import authz, service_tools, stream
from ..features import runs as run_api
from ..models import ACTIVE, Approval, Run, Space
from ..utils import audit, events, spaces
from ..utils.crypto import digest
from . import agents
from .auth import Caller, In, within
from .errors import ApiError, conflict, invalid, not_found
from .schemas import ApprovalIn, AskIn, MessageIn, RunControl

router = APIRouter(prefix="/namespaces/{namespace}", tags=["runs"])
read, run = within("read"), within("run")
log = logging.getLogger("oce.control")
DECISIONS = {
    "accept": "accept",
    "accept_for_run": "acceptForSession",
    "decline": "decline",
    "cancel": "cancel",
}
Idem = Header(
    default=None, alias="Idempotency-Key", max_length=200, description="The same key and body: the same run"
)

Meta = Query(
    default=[], description="key=value of the metadata, e.g. issue=ENG-12; more than one: all must match"
)


def pairs(items: list[str], what: str) -> list[tuple[str, str]]:
    """key=value filters of a list."""
    found = [item.partition("=") for item in items]
    if not all(sep for _, sep, _ in found):
        raise invalid(f"{what} must be key=value")
    return [(name, value) for name, _, value in found]


def out(space: Space, r: Run, brief: bool = False) -> dict:
    t, result = r.trigger or {}, dict(r.result or {})
    if brief:
        result.pop("patch", None)
    output = r.output or ""
    return {
        "id": str(r.id), "number": r.number, "agent": spaces.shown(space.id, r.agent_key),
        "kind": "code" if r.kind == "code" else "ask", "status": r.status, "model": r.model, "effort": r.effort,
        "output": output[:2000] if brief else output, "result": result, "error": r.error,
        "client": t.get("client"), "user": t.get("user"), "conversation": t.get("conversation"),
        "task_group": t.get("task_group"), "task": t.get("task"), "schedule": t.get("schedule"),
        "metadata": t.get("metadata") or {}, "created_at": r.created_at, "started_at": r.started_at, "finished_at": r.finished_at,
    }  # fmt: skip


async def find(space: Space, run_id: uuid.UUID) -> Run:
    async with Session() as db:
        r = await db.get(Run, run_id)
    if r is None or r.workspace_id != space.id:
        raise not_found("run")
    return r


async def view(space: Space, run_id: uuid.UUID) -> dict:
    r = await find(space, run_id)
    async with Session() as db:
        q = select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
        waiting = (await db.scalars(q.order_by(Approval.id))).all()
    return {**out(space, r), "approvals": [
        {"id": str(a.id), "kind": a.kind, "request": a.request} for a in waiting]}  # fmt: skip


async def wait(check, wait_s: float) -> None:
    """Until `check()` is true, at most `wait_s`."""
    end = asyncio.get_running_loop().time() + wait_s
    pause = 0.2
    while not await check() and (left := end - asyncio.get_running_loop().time()) > 0:
        await asyncio.sleep(min(pause, left))
        pause = min(pause * 1.5, 1.5)


async def run_rests(space: Space, run_id: uuid.UUID) -> bool:
    """It ended, or a person must decide something."""
    return (await find(space, run_id)).status not in ("queued", "running")


async def permit(
    space: Space, who: Caller, action: str, resource: dict, user: str | None, context: dict
) -> None:
    """Ask the authz-svc whether this client may start something."""
    subject = {"type": "client", "id": who.name, "properties": {"user": user}}
    d = await authz.check(space, action, subject, resource, {"user": user, **context}, actor=who.name)
    if d.decision == "ask":
        raise ApiError(
            403, "approval_required", f"authz-svc wants a person to decide first: {d.reason or action}",
            {"answered": d.answered},
        )  # fmt: skip
    if not d.allowed:
        raise ApiError(
            403, "denied_by_authz", d.reason or f"authz-svc refused {action}", {"answered": d.answered}
        )


async def _made_before(run_id: uuid.UUID, same: str) -> bool:
    """Did a call with this Idempotency-Key make the run already?"""
    async with Session() as db:
        old = await db.get(Run, run_id)
    if old is not None and (old.trigger or {}).get("request") != same:
        raise conflict("this Idempotency-Key was used with another request")
    return old is not None


async def _room(space: Space) -> None:
    """429 when too many runs of the namespace wait for their start already."""
    most = settings().oce_max_queued_runs
    async with Session() as db:
        queued = await db.scalar(select(func.count()).select_from(Run).where(
            Run.workspace_id == space.id, Run.status == "queued"))  # fmt: skip
    if queued >= most:
        raise ApiError(429, "too_many_runs", f"{queued} runs of this namespace wait for their start: try again later",
                       {"limit": most})  # fmt: skip


async def start(
    space: Space,
    key: str,
    body: AskIn,
    who: Caller,
    idem: str | None = None,
    schedule: tuple[str, uuid.UUID] | None = None,
) -> tuple[uuid.UUID, bool]:
    """(run id, is it new). The same Idempotency-Key and body give the run that the first call made. `schedule`: the
    key of the schedule that asks, and the id that its run gets (timer.py)."""
    agent = await agents.find(space, key)
    same = digest(json.dumps([key, body.model_dump(mode="json", exclude={"wait_s"})], sort_keys=True))
    run_id = (
        uuid.uuid5(space.id, f"ask:{who.name}:{idem}") if idem else schedule[1] if schedule else uuid.uuid4()
    )
    if idem and await _made_before(run_id, same):
        return run_id, False
    await _room(space)
    context = {"message": body.message, "metadata": body.metadata, "run_id": str(run_id)}
    context |= {"schedule": schedule[0]} if schedule else {}
    await permit(space, who, "run.start", {"type": "agent", "id": key}, body.user, context)
    trigger = {
        # one session per client, person and conversation: nobody continues another one's conversation
        "by": f"{who.name}/{body.user or ''}", "conversation": body.conversation, "client": who.name,
        "user": body.user, "metadata": body.metadata, "request": same,
    }  # fmt: skip
    trigger |= {"schedule": schedule[0]} if schedule else {}
    try:
        await run_api.runs_start(run_api.RunStart(
            run_id=run_id, workspace_id=space.id, agent_key=agent.key, agent_user_id=uuid.uuid5(space.id, agent.key),
            kind="chat", input={"message": body.message}, trigger=trigger, rules={},
            run_token=secrets.token_urlsafe(32)))  # fmt: skip
    except IntegrityError, RpcError:
        # the same call came twice at once, and the other one was faster
        if idem and await _made_before(run_id, same):
            return run_id, False
        raise
    await audit.record(
        space.id, who.name, "run.start", key, detail={"run_id": str(run_id), "user": body.user}
    )
    return run_id, True


@router.post("/agents/{agent}/ask", status_code=202, summary="Ask an agent", tags=["ask"])
async def ask(agent: str, body: AskIn, response: Response, at: In = Depends(run),
              idempotency_key: str | None = Idem) -> dict:  # fmt: skip
    """202 while the run goes on; 200 when it ended within `wait_s`."""
    run_id, _ = await start(at.space, agent, body, at.who, idempotency_key)
    if body.wait_s:
        await wait(lambda: run_rests(at.space, run_id), body.wait_s)
    seen = await view(at.space, run_id)
    if seen["status"] not in ACTIVE:
        response.status_code = 200
    return seen


@router.get("/runs", summary="List runs, newest first")
async def list_runs(at: In = Depends(read), status: str | None = None, agent: str | None = None,
                    task_group: uuid.UUID | None = None, schedule: str | None = None, metadata: list[str] = Meta, limit: int = Query(default=50, ge=1, le=200),
                    offset: int = Query(default=0, ge=0)) -> dict:  # fmt: skip
    q = select(Run).where(Run.workspace_id == at.space.id).order_by(Run.created_at.desc(), Run.id)
    if status:
        q = q.where(Run.status == status)
    if agent:
        q = q.where(Run.agent_key == spaces.stored(at.space.id, agent))
    if task_group:
        q = q.where(Run.trigger["task_group"].as_string() == str(task_group))
    if schedule:
        q = q.where(Run.trigger["schedule"].as_string() == schedule)
    for name, value in pairs(metadata, "metadata"):
        q = q.where(Run.trigger[("metadata", name)].as_string() == value)
    async with Session() as db:
        rows = (await db.scalars(q.limit(limit).offset(offset))).all()
    return {"items": [out(at.space, r, brief=True) for r in rows]}


@router.get("/runs/{run_id}", summary="One run; wait_s waits for its end")
async def get_run(
    run_id: uuid.UUID, at: In = Depends(read), wait_s: float = Query(default=0, ge=0, le=600)
) -> dict:
    if wait_s:
        await wait(lambda: run_rests(at.space, run_id), wait_s)
    return await view(at.space, run_id)


@router.post("/runs/{run_id}/control", summary="Stop, pause or resume a run")
async def control_run(run_id: uuid.UUID, body: RunControl, at: In = Depends(run)) -> dict:
    await find(at.space, run_id)
    await run_api.runs_control(str(run_id), body.action, body.user or at.who.name)
    await audit.record(
        at.space.id, at.who.name, f"run.{body.action}", str(run_id), detail={"user": body.user}
    )
    return await view(at.space, run_id)


@router.post("/runs/{run_id}/message", summary="Say something to a run that is going on")
async def message_run(run_id: uuid.UUID, body: MessageIn, at: In = Depends(run)) -> dict:
    await say(at, await find(at.space, run_id), body)
    return await view(at.space, run_id)


async def say(at: In, r: Run, body: MessageIn) -> None:
    """A message makes the agent work, for whoever sends it: it is asked about like a start."""
    if r.status not in ACTIVE:
        raise conflict(f"run is {r.status}")
    t, agent = r.trigger or {}, spaces.shown(at.space.id, r.agent_key)
    context = {"operation": "message", "run_id": str(r.id), "message": body.text, "task_group": t.get("task_group"),
               "task": t.get("task"), "metadata": t.get("metadata") or {}}  # fmt: skip
    if r.kind == "code":
        what = "task_group.create", {"type": "namespace", "id": at.space.key}
        context["tasks"] = [{"key": t.get("task"), "agent": agent, "kind": "code"}]
    else:
        what = "run.start", {"type": "agent", "id": agent}
    await permit(at.space, at.who, *what, body.user, context)
    await run_api.runs_message(str(r.id), body.text, body.user or at.who.name)
    await audit.record(at.space.id, at.who.name, "run.message", str(r.id), detail={"user": body.user})


@router.post("/runs/{run_id}/approvals/{approval_id}", summary="Decide what a run waits for")
async def approve_run(
    run_id: uuid.UUID, approval_id: uuid.UUID, body: ApprovalIn, at: In = Depends(run)
) -> dict:
    await find(at.space, run_id)
    by = body.user or at.who.name  # the audit event has it whole, `decided_by` 80 characters
    # `cancel` ends the run, whoever asked: Codex, or the guard of a tool
    res = await run_api.runs_approve(
        str(run_id), str(approval_id), DECISIONS[body.decision], by[:80], ends=body.decision == "cancel"
    )
    await wait(lambda: _took(run_id, approval_id), 5)
    async with Session() as db:  # what counts: a pause or the end of the run may have been faster
        kept = await db.scalar(select(Approval.decision).where(Approval.id == approval_id))
    late = bool(kept) and kept != DECISIONS[body.decision]
    await audit.record(at.space.id, at.who.name, "run.approval", str(run_id), "late" if late else "ok",
                       detail={"approval_id": res["approval_id"], "decision": body.decision, "user": body.user})  # fmt: skip
    if late:
        raise conflict(
            "too late: the run was paused, stopped or timed out first, and that closed the approval"
        )
    return {"approval_id": res["approval_id"], "decision": body.decision}


async def _took(run_id: uuid.UUID, approval_id: uuid.UUID) -> bool:
    """The run has the decision and goes on, or waits for another one: who reads it now sees no old `waiting`."""
    async with Session() as db:
        q = select(Approval.id).where(Approval.run_id == run_id, Approval.status == "pending")
        still_open = (await db.scalars(q)).all()
        status = await db.scalar(select(Run.status).where(Run.id == run_id))
    return approval_id not in still_open and (status != "waiting" or bool(still_open))


def told(space: Space, ev: dict) -> dict:
    """An event as `/v1` shows it: with the names that its other answers use."""
    d = dict(ev["data"])
    match ev["type"]:
        case "run.queued":
            d = {
                "agent": spaces.shown(space.id, d["agent"]),
                "kind": "code" if d["kind"] == "code" else "ask",
            }
        case "run.started":
            keep = ("model", "effort", "requested_model", "requested_effort")
            d = {"agent": spaces.shown(space.id, d["agent_key"]), **{f: d.get(f) for f in keep},
                 "tools": [service_tools.public(t) for t in d.get("tools") or []]}  # fmt: skip
        case "agent.deploying":
            d["agent"] = spaces.shown(space.id, d.pop("agent_key"))
        case "tool.call" | "tool.result":  # Codex and OCE each say it in their own way
            args = d.pop("arguments", None)
            if isinstance(args, str):  # what is no JSON (NaN, 1e999, too deep) stays the text it is
                with contextlib.suppress(ValueError, RecursionError):
                    found = json.loads(args or "{}")
                    json.dumps(found, allow_nan=False)
                    args = found
            d = {"call_id": d.get("call_id") or d.get("item_id"), "name": service_tools.public(d.get("name") or ""),
                 "arguments": args, "ok": d.get("ok"), "result": d.get("result")}  # fmt: skip
            for gone in ("ok", "result") if ev["type"] == "tool.call" else ("arguments",):
                del d[gone]
        case "approval.resolved":
            d["decision"] = {"acceptForSession": "accept_for_run"}.get(d["decision"], d["decision"])
        case "run.finished":  # one that never started has neither
            d = {"output": "", "result": {}, **d}
    return {**ev, "data": d}


def shown(space: Space, ev: dict) -> dict:
    """One event that cannot be read must not end the stream: it would do so at each new connection."""
    try:
        return told(space, ev)
    except Exception:
        log.exception("event %s of type %s", ev.get("seq"), ev.get("type"))
        return {**ev, "data": {}}


def sse(space: Space, source: uuid.UUID, request: Request, since: int | None) -> StreamingResponse:
    """Events after `since` (or Last-Event-ID), then live ones, until the last."""
    try:
        return stream.EventStream(source, request, since, lambda ev: shown(space, ev))
    except events.TooManyStreams as e:
        raise ApiError(429, "too_many_streams", str(e), {"limit": e.limit}) from None


SSE = {
    200: {
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
        "description": "Server-sent events",
    }
}


@router.get("/runs/{run_id}/events", summary="A run's events, live (SSE)", responses=SSE,
            response_class=StreamingResponse)  # fmt: skip
async def run_events(run_id: uuid.UUID, request: Request, at: In = Depends(read),
                     since: int | None = None) -> StreamingResponse:  # fmt: skip
    await find(at.space, run_id)
    return sse(at.space, run_id, request, since)
