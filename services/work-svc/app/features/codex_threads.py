"""Codex task threads (R87): hand a task (or an issue) to a code agent and talk with its Codex session.

A code agent is an agent member whose harness runs on Codex (`runner: codex`). No agent is built in (R89). Each task
(or an issue without a task) has **one Codex thread** in oce-svc: its clone, branch and Codex session live in
`.data/oce-runs/threads/<ws>/<task>` and survive between runs (oce-svc runners/codex.py).

- Assigning an issue or a task to a code agent starts a code run on its thread at once (`on_assigned`), straight on
  Codex app-server in the sandbox, never through OpenClaw Enterprise. The person who assigned it is the run's
  starter, so the R86 rule holds: Cedar must allow both the agent and the person.
- `POST …/codex-thread/messages`: while a run is live the text steers it (`turn/steer`); otherwise it starts the
  next run, which resumes the same Codex thread with only that text. One live run per thread (oce-svc refuses more).
- `GET …/codex-thread`: the thread's runs, oldest first, and the live one.

Who: reading needs `issue.read`; talking needs `issue.update` (asking for code changes = working on the issue), the
same as starting a code run. Everything here is agentic: 403 when NON_AGENTIC=TRUE.
"""

import logging
import uuid
from typing import Literal

from doublea_common.jsonrpc import RpcError
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Issue, RepoProvider, Repository, RepoStatus, Task, Team, User, UserKind
from ..utils import access
from ..utils.flags import agentic_enabled
from . import agent_pick, agents
from .agent_runs import RunIn, start_run

log = logging.getLogger("work.codex_threads")
router = APIRouter(prefix="/api/v1/agentic", tags=["codex-threads"], dependencies=[Depends(agentic_enabled)])
ACTIVE = {"queued", "running", "waiting", "paused"}
KEY = r"^[a-z][a-z0-9-]{1,79}$"


class ThreadMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    agent_key: str | None = Field(
        default=None, pattern=KEY
    )  # first run only; later runs keep the thread's agent


class ThreadRunOut(BaseModel):
    run_id: str
    number: int | None = None
    agent_key: str
    status: str
    message: str | None = None  # what the person asked in this run
    output: str | None = None  # the agent's answer (first 500 characters; GET /runs/{id} has all of it)
    error: str | None = None
    by: str | None = None
    created_at: str | None = None
    finished_at: str | None = None


class CodexThreadOut(BaseModel):
    key: uuid.UUID
    kind: Literal["task", "issue"]
    label: str  # ENG-12.3 / ENG-12
    agent_key: str | None = None
    live_run_id: str | None = None
    branch: str | None = None
    pull_request: str | None = None
    runs: list[ThreadRunOut] = []


class ThreadSendOut(BaseModel):
    mode: Literal["steer", "start"]
    run_id: str
    number: int | None = None
    stream: str


async def _runs(ws: uuid.UUID, key: uuid.UUID) -> list[dict]:
    rows = await agents.oce("runs.list", {"workspace_id": str(ws), "thread": str(key), "limit": 200})
    return list(reversed(rows or []))  # oldest first: a conversation


def _thread_out(key: uuid.UUID, kind: str, label: str, rows: list[dict]) -> CodexThreadOut:
    live = next((r for r in reversed(rows) if r.get("status") in ACTIVE), None)
    branch = pr = None
    for r in rows:
        res = r.get("result") or {}
        branch = (res.get("thread") or {}).get("branch") or (res.get("git") or {}).get("branch") or branch
        pr = res.get("pull_request") or pr
    runs = [ThreadRunOut(
        run_id=r["id"], number=r.get("number"), agent_key=r.get("agent_key", ""), status=r.get("status", ""),
        message=(r.get("input") or {}).get("message"), output=r.get("output") or None, error=r.get("error"),
        by=(r.get("trigger") or {}).get("by"), created_at=r.get("created_at"), finished_at=r.get("finished_at"),
    ) for r in rows]  # fmt: skip
    return CodexThreadOut(key=key, kind=kind, label=label, agent_key=rows[-1]["agent_key"] if rows else None,
                          live_run_id=live["id"] if live else None, branch=branch, pull_request=pr, runs=runs)  # fmt: skip


async def team_repository(db: AsyncSession, t: Team) -> uuid.UUID | None:
    """The team's GitHub repository when there is exactly one ready (else the run makes a patch)."""
    ids = (await db.scalars(select(Repository.id).where(
        Repository.workspace_id == t.workspace_id, Repository.team_id == t.id,
        Repository.provider == RepoProvider.github, Repository.status == RepoStatus.ready))).all()  # fmt: skip
    return ids[0] if len(ids) == 1 else None


def first_message(i: Issue, task: Task | None, tasks: list[Task] | None = None) -> str:
    if task is not None:
        return f"Task {task.identifier}: {task.title}\n\n{task.description or ''}".strip()
    lines = [f"Issue {i.identifier}: {i.title}", "", i.description or ""]
    if tasks:
        lines += ["", "Tasks:"] + [f"- {x.identifier} {x.title} ({x.status.value})" for x in tasks]
    return "\n".join(lines).strip()


async def send(db: AsyncSession, p: Principal, i: Issue, t: Team, task: Task | None, text: str,
               agent_key: str | None = None) -> ThreadSendOut:  # fmt: skip
    """Steer the thread's live run, or start the next run on it (which resumes the Codex session).
    The agent: the thread's last one, else the given key, else the workspace's code agent (agent_pick, R89).
    """
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    key, label = (task.id, task.identifier) if task else (i.id, i.identifier)
    rows = await _runs(t.workspace_id, key)
    live = next((r for r in reversed(rows) if r.get("status") in ACTIVE), None)
    if live is not None:
        await agents.oce("runs.message", {"run_id": live["id"], "text": text, "by": str(p.user_id)})
        return ThreadSendOut(mode="steer", run_id=live["id"], number=live.get("number"),
                             stream=f"/api/v1/agentic/runs/{live['id']}/stream")  # fmt: skip
    last = rows[-1] if rows else None
    kept = (last or {}).get("agent_key")
    if kept and not await agent_pick.usable(db, t.workspace_id, kept):
        kept = None  # the thread's agent was disabled or removed (R89): the given key, else a default
    agent_key = kept or await agent_pick.pick(db, t.workspace_id, "code", agent_key)
    repo = (last or {}).get("trigger", {}).get("repository_id") if last else None
    repo_id = uuid.UUID(repo) if repo else await team_repository(db, t)
    body = RunIn(agent_key=agent_key, kind="code", issue_id=i.id, task_id=task.id if task else None, message=text,
                 repository_id=repo_id)  # fmt: skip
    res = await start_run(db, p, body, thread=(key, label))
    return ThreadSendOut(mode="start", run_id=res["run_id"], number=res.get("number"), stream=res["stream"])


@router.get("/tasks/{task_id}/codex-thread")
async def get_task_codex_thread(
    task_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> CodexThreadOut:
    task, i, t = await access.task(db, p, task_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    return _thread_out(task.id, "task", task.identifier, await _runs(t.workspace_id, task.id))


@router.get("/issues/{issue_id}/codex-thread")
async def get_issue_codex_thread(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> CodexThreadOut:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    return _thread_out(i.id, "issue", i.identifier, await _runs(t.workspace_id, i.id))


@router.post("/tasks/{task_id}/codex-thread/messages", status_code=202)
async def send_task_codex_message(
    task_id: uuid.UUID,
    body: ThreadMessageIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ThreadSendOut:
    task, i, t = await access.task(db, p, task_id)
    return await send(db, p, i, t, task, body.text, body.agent_key)


@router.post("/issues/{issue_id}/codex-thread/messages", status_code=202)
async def send_issue_codex_message(
    issue_id: uuid.UUID,
    body: ThreadMessageIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ThreadSendOut:
    i, t = await access.issue(db, p, issue_id)
    return await send(db, p, i, t, None, body.text, body.agent_key)


# ---------- assignment hands the work to Codex ----------
async def code_agent_key(db: AsyncSession, user_id: uuid.UUID | None, ws: uuid.UUID) -> str | None:
    """The agent key when this user is a code agent (Codex harness) at home in this workspace, else None."""
    u = await db.get(User, user_id) if user_id else None
    if u is None or u.kind != UserKind.agent or not u.agent_key:
        return None
    try:
        await agents.find(db, ws, u.agent_key)  # home workspace only (R23)
        a = await agents.oce("agents.get", {"key": u.agent_key})
        runners = {h["key"]: h.get("runner") for h in await agents.oce("harness.list", {}) or []}
    except HTTPException, RpcError:
        return None
    return (
        u.agent_key
        if a.get("status", "active") == "active" and runners.get(a.get("harness_key")) == "codex"
        else None
    )


async def on_assigned(db: AsyncSession, p: Principal, i: Issue, t: Team, task: Task | None,
                      old_assignee: uuid.UUID | None) -> str | None:  # fmt: skip
    """Called after an issue or task is saved. A new code-agent assignee starts a run on the thread. Best effort:
    the assignment is already saved; a refusal (Cedar, no OpenAI key, a busy thread) is only logged. People only:
    an agent handing work to Codex (R86 tools) does not start runs, so agents cannot loop each other."""
    new = task.assignee_id if task else i.assignee_id
    if settings().non_agentic or p.kind != UserKind.human or not new or new == old_assignee:
        return None
    key = await code_agent_key(db, new, t.workspace_id)
    if key is None:
        return None
    tasks = None
    if task is None:
        tasks = (await db.scalars(select(Task).where(Task.issue_id == i.id).order_by(Task.number))).all()
    try:
        out = await send(db, p, i, t, task, first_message(i, task, list(tasks or [])), key)
    except (HTTPException, RpcError) as e:
        log.warning("assigning %s to %s did not start a run: %s", task.identifier if task else i.identifier, key,
                    getattr(e, "detail", None) or getattr(e, "message", e))  # fmt: skip
        return None
    return out.run_id
