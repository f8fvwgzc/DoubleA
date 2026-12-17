"""Agentic work: task proposals, accepting them, task runs, chat. Off when NON_AGENTIC=TRUE.

frontend -> F5 ingress -> work-svc -> oce-svc. Each of these is an agent run (agent_runs.py): work-svc asks Cedar
whether the caller may use the agent and what the agent may do; the rules and a run token travel with the run.
No route assumes an agent key (R89): without `agent_key` the workspace's first fitting agent runs (agent_pick.py),
and a workspace with no agent answers 409.
"""

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Comment, Project, Task, User, UserKind
from ..schemas import AcceptProposalsIn, ChatIn, ProposeOut, TaskOut
from ..utils import access, context_sync, public_ids
from ..utils.flags import agentic_enabled
from . import agent_pick, agents, chat_turn
from .agent_runs import SSE_HEADERS, RunIn, relay, start_run

log = logging.getLogger("agentic")
router = APIRouter(prefix="/api/v1/agentic", tags=["agentic"], dependencies=[Depends(agentic_enabled)])


PROPOSE_WAIT_S = 180  # how long "Propose tasks" waits for its run
NOT_DONE = ("queued", "running", "waiting", "paused")  # run states before the end
OUTPUT_CUT = 20_000  # oce-svc cuts `run.finished.output` here; the run row keeps the full answer


async def _issue_ctx(db: AsyncSession, i, t) -> dict:
    project = await db.get(Project, i.project_id)
    rows = await db.execute(
        select(Comment.body, User.name, User.kind)
        .outerjoin(User, User.id == Comment.author_id)
        .where(Comment.issue_id == i.id)
        .order_by(Comment.created_at)
    )
    existing = list((await db.execute(select(Task.title).where(Task.issue_id == i.id))).scalars())
    return {
        "identifier": i.identifier, "title": i.title, "description": i.description or "",
        "status": i.status.value, "priority": i.priority, "estimate": i.estimate,
        "project": project.name if project else None, "team": t.name,
        "estimate_scale": t.estimate_type.value, "estimate_options": access.estimate_options(t),
        "comments": [
            {"author": f"agent:{name}" if kind == UserKind.agent else name, "body": body}
            for body, name, kind in rows
        ],
        "existing_tasks": existing,
    }  # fmt: skip


async def _scope(db: AsyncSession, i, t) -> tuple[Project, object] | None:
    pr = await db.get(Project, i.project_id) if i.project_id else None
    return (pr, t) if pr else None


# ---------- task proposals from an issue (a propose run, waited for) ----------
@router.post("/issues/{issue_id}/propose-tasks")
async def propose_tasks(
    issue_id: uuid.UUID,
    agent_key: str | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ProposeOut:
    """Without `agent_key`: the workspace's first agent that can propose (R89). The answer names the agent used.
    502: the run failed (with its error). 504: the run is not done after 180 s; it goes on in oce-svc."""
    ws = await agents.in_workspace(db, p, "agent.use")  # Cedar first: a refused caller learns nothing (403)
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "agent.use", authz.issue(i, t))
    agent_key = await agent_pick.pick(db, ws, "propose", agent_key)
    body = RunIn(agent_key=agent_key, kind="propose", issue_id=issue_id)
    run = await start_run(db, p, body, {"issue": await _issue_ctx(db, i, t)})
    # `agents.oce` outlives this wait: a stopped OCE Agent is deployed first and may wait for a free slot (R90)
    done = await agents.oce("runs.wait", {"run_id": run["run_id"], "timeout_s": PROPOSE_WAIT_S})
    if done.get("status") in NOT_DONE:  # the run goes on in oce-svc; it is not a failure
        raise HTTPException(504, "the agent is still starting or working: try again in a minute")
    if done.get("status") != "succeeded":
        raise HTTPException(
            502, f"agent run {done.get('status')}: {done.get('error') or 'no answer in time'}"
        )
    return ProposeOut(agent_key=agent_key, tasks=(done.get("result") or {}).get("tasks") or [])


@router.post("/issues/{issue_id}/accept-tasks", status_code=201)
async def accept_tasks(
    issue_id: uuid.UUID,
    body: AcceptProposalsIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> list[TaskOut]:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "task.write", authz.issue(i, t))
    opts = access.estimate_options(t)
    agent = await agents.find(
        db, t.workspace_id, await agent_pick.pick(db, t.workspace_id, "propose", body.agent_key)
    )
    created = [
        Task(issue_id=i.id, title=tp.title, description=tp.description, sort_order=n, source="agent",
             estimate=tp.estimate if tp.estimate in opts else None, agent_id=agent.id)  # fmt: skip
        for n, tp in enumerate(body.tasks)
    ]
    await public_ids.number_tasks(db, i, created)
    db.add_all(created)
    await db.flush()
    out = [TaskOut.model_validate(x) for x in created]
    await events.commit(db, p, ws_id=t.workspace_id, entity="issue", entity_id=i.id, action="updated",
                        changes={"tasks_added": len(out)})  # fmt: skip
    context_sync.upsert(t.workspace_id, p, "task", out)
    return out


# ---------- task execution: a code run in the sandbox (Codex app-server) ----------
@router.post("/tasks/{task_id}/execute", status_code=202)
async def execute_task(
    task_id: uuid.UUID,
    agent_key: str | None = None,
    repository_id: uuid.UUID | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Starts the run and returns at once; watch it on `stream`, steer it with control/messages/approvals.
    Without `agent_key`: the workspace's code agent (Codex harness), else its first agent (R89)."""
    task, i, t = await access.task(db, p, task_id)
    await authz.check(db, p, "task.write", authz.issue(i, t))
    agent_key = await agent_pick.pick(db, t.workspace_id, "code", agent_key)
    agent = await agents.find(db, t.workspace_id, agent_key)
    ap = await agents.as_principal(db, agent, t.workspace_id)
    await authz.check(db, ap, "task.write", authz.issue(i, t))  # the agent itself must be allowed too
    message = f"Task: {task.title}\n\n{task.description or ''}".strip()
    body = RunIn(agent_key=agent_key, kind="code", issue_id=i.id, task_id=task.id, message=message,
                 repository_id=repository_id)  # fmt: skip
    return await start_run(db, p, body, thread=(task.id, task.identifier))  # the task's Codex thread (R87)


# ---------- real-time chat: a chat run, its events translated for the chat page and sidebar (R45, R82) ----------
@router.post("/chat")
async def chat(body: ChatIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)):
    """SSE `started` ({agent, run_id, chat: {id, number, title} | null}) first, then `delta` (JSON text),
    `approval` ({run_id, approval_id, tool, summary}: the run waits for Accept/Decline at
    `POST /runs/{run_id}/approvals/{approval_id}`), `done` ({agent, run_id}) or `error` (JSON text); `: ping`
    comments pass through. Without `chat_id` (and without the old `conversation_id`) a chat is created and saved
    (chat_turn.py). The full run stream with resume is `GET /runs/{id}/stream`."""
    turn = await chat_turn.prepare(db, p, body)
    run = await start_run(db, p, turn.run_in, turn.extra)
    await turn.started(db, run["run_id"])
    agent, chat_ref = turn.run_in.agent_key, turn.ref()

    async def translate():
        yield _sse("started", {"agent": agent, "run_id": run["run_id"],
                               "chat": chat_ref.model_dump(mode="json") if chat_ref else None})  # fmt: skip
        buf, told = "", set()
        async for chunk in relay(uuid.UUID(run["run_id"])):
            buf += chunk.decode(errors="replace")
            while "\n\n" in buf:
                frame, buf = buf.split("\n\n", 1)
                if frame and all(line.startswith(":") for line in frame.splitlines()):
                    yield b": ping\n\n"  # keep-alive through proxies with idle timeouts
                    continue
                ev = dict(
                    line.split(": ", 1) for line in frame.splitlines() if ": " in line and line[0] != ":"
                )
                kind, data = ev.get("event"), json.loads(ev.get("data") or "null")
                if kind == "delta":
                    yield _sse("delta", data.get("text", "") if isinstance(data, dict) else data)
                elif kind == "approval.needed" and isinstance(data, dict):
                    yield _sse("approval", _approval(run["run_id"], data))
                elif kind == "agent.deploying" and isinstance(data, dict):
                    reason = data.get("reason") or "starting"  # R90: its OCE Agent starts or waits for a slot
                    if reason not in told:
                        told.add(reason)
                        yield _sse("deploying", {k: data.get(k) for k in DEPLOYING} | {"reason": reason})
                elif kind == "error" and isinstance(data, str):
                    yield _sse("error", data)  # the stream broke; the run goes on (GET the chat later)
                    return
                elif kind == "run.finished":
                    ok = data.get("status") == "succeeded"
                    text = (data.get("output") if ok else data.get("error") or data.get("status")) or ""
                    if ok and len(text) >= OUTPUT_CUT:
                        text = await _whole(run["run_id"], text)
                    await turn.finish(ok, text)
                    if ok:
                        yield _sse("done", {"agent": agent, "run_id": run["run_id"]})
                    else:
                        yield _sse("error", data.get("error") or data.get("status"))
                    return

    return StreamingResponse(translate(), media_type="text/event-stream", headers=SSE_HEADERS)


DEPLOYING = ("agent_key", "name", "model", "effort")  # the chat's `deploying` frame, plus `reason`


async def _whole(run_id: str, cut: str) -> str:
    """The full answer of a run whose `run.finished` text was cut, as `GET /agent-chats/{id}` would save it. The
    cut text when oce-svc does not answer."""
    try:
        return (await agents.oce("runs.get", {"run_id": run_id})).get("output") or cut
    except Exception as e:  # noqa: BLE001  (the stream must still end cleanly)
        log.warning("reading the full answer of run %s failed: %s", run_id, e)
        return cut


def _approval(run_id: str, d: dict) -> dict:
    """oce-svc `approval.needed` → the chat's Accept/Decline card."""
    tool = d.get("tool") or d.get("kind") or "action"
    summary = d.get("summary") or d.get("reason") or d.get("command") or f"{tool} wants your approval"
    return {
        "run_id": run_id,
        "approval_id": d.get("approval_id"),
        "tool": tool,
        "summary": str(summary)[:500],
    }


def _sse(event: str, data) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
