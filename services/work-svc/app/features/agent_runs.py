"""Agent runs (R35, R55, specs/agent-runs.md): start, watch live, steer, approve. Off when NON_AGENTIC=TRUE.

frontend → work-svc → oce-svc. work-svc asks Cedar twice: may the caller use this agent here, and what may the
agent do (its rules, plus issue-level actions). It mints the run token and starts the run in oce-svc, which
queues it. Live events: `GET /runs/{id}/stream` relays oce-svc's resumable SSE (`Last-Event-ID` / `?since=`).
Control (stop, pause, resume), messages into a live run and approvals go to oce-svc, which routes them to the
instance running it. People see a run's `number` ("Run #12", per workspace, R79), never its id:
`GET /runs/by-number/{n}` is how the live view drawer (`?run=12`) finds it.
"""

import json
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
lazy import httpx

from ..config import settings
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Issue, Project, Team
from ..utils import access, clients, run_tokens
from ..utils.flags import agentic_enabled
from . import agents

router = APIRouter(prefix="/api/v1/agentic", tags=["agent-runs"], dependencies=[Depends(agentic_enabled)])
ISSUE_ACTIONS = ["issue.read", "comment.create", "artifact.create", "task.write"]
# oce-svc gates its R86 writes on these; propose runs drop them (task.write stays: it is tasks_propose)
PROPOSE_DROPS = {"team.create", "project.create", "issue.create", "issue.update"}
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class RunIn(BaseModel):
    agent_key: str
    kind: Literal["chat", "propose", "plan", "code"] = "chat"
    message: str | None = Field(default=None, max_length=20_000)
    issue_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    conversation: str | None = Field(default=None, max_length=160)
    repository_id: uuid.UUID | None = None  # code runs on a connected GitHub repository
    model: str | None = None  # asked for; oce-svc's router uses it only when the admin enabled it (R59)
    effort: str | None = None


class ControlIn(BaseModel):
    action: Literal["stop", "pause", "resume"]


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


class ApprovalIn(BaseModel):
    decision: Literal["accept", "acceptForSession", "decline", "cancel"]


async def start_run(
    db: AsyncSession, p: Principal, body: RunIn, issue_input: dict | None = None,
    thread: tuple[uuid.UUID, str] | None = None,
) -> dict:
    """Cedar checks, rules, token, then oce-svc `runs.start`. Returns oce-svc's answer + the stream URL.
    `thread` (task or issue id, its identifier): a code run on that task's Codex thread (R87, codex_threads.py)."""
    ws = await agents.in_workspace(db, p, "agent.use")
    agent = await agents.find(db, ws, body.agent_key)
    ap = await agents.as_principal(db, agent, ws)
    i = t = pr = None
    if body.issue_id:
        i, t = await access.issue(db, p, body.issue_id)
        issue_entity = authz.issue(i, t)
        await authz.check(db, p, "agent.use", issue_entity)
        if body.kind == "code":
            await authz.check(db, p, "issue.update", issue_entity)  # asking for code changes = working on it
        pr = await db.get(Project, i.project_id)
    elif body.kind in ("propose", "code"):
        raise HTTPException(422, f"{body.kind} runs need an issue")
    rules = await agents.rules_for(db, agent, ws, (pr, t) if pr else None)
    if i is not None:
        extra = await authz.allowed_actions(db, ap, ISSUE_ACTIONS, authz.issue(i, t))
        rules["actions"] = sorted({*rules["actions"], *extra})
    if body.kind == "propose":  # proposals wait for a person: no direct writes (R86)
        rules["actions"] = [a for a in rules["actions"] if a not in PROPOSE_DROPS]
    if body.kind == "code" and not {"exec", "fs_write"} <= set(rules["tools_allow"]):
        raise HTTPException(
            403, "Cedar: this agent may not run code in this project (needs tools.run + tools.write)"
        )
    run_id = uuid.uuid4()
    claims = run_tokens.RunClaims(agent.id, ws, run_id, pr.id if pr else None, i.id if i else None, p.user_id)
    trigger = {"by": str(p.user_id), "issue_id": str(i.id) if i else None,
               "issue_identifier": i.identifier if i else None, "project_id": str(pr.id) if pr else None,
               "task_id": str(body.task_id) if body.task_id else None, "conversation": body.conversation,
               "repository_id": str(body.repository_id) if body.repository_id else None,
               "thread": str(thread[0]) if thread else None, "thread_label": thread[1] if thread else None}  # fmt: skip
    inp = {"message": body.message, "model": body.model, "effort": body.effort, **(issue_input or {})}
    if i is not None and "issue" not in inp:
        inp |= {"title": i.title, "description": i.description or "",
                "issue": {"identifier": i.identifier, "title": i.title, "description": i.description or "",
                          "status": i.status.value, "priority": i.priority}}  # fmt: skip
    res = await agents.oce("runs.start", {
        "run_id": str(run_id), "workspace_id": str(ws), "agent_key": body.agent_key, "agent_user_id": str(agent.id),
        "kind": body.kind, "input": {k: v for k, v in inp.items() if v is not None},
        "trigger": {k: v for k, v in trigger.items() if v}, "rules": rules,
        "run_token": run_tokens.mint(claims, body.kind)})  # fmt: skip
    return {**res, "stream": f"/api/v1/agentic/runs/{run_id}/stream"}


async def owned_run(db: AsyncSession, p: Principal, run_id: uuid.UUID | int, control: bool = False) -> dict:
    """The run (by id, or by its public number), if it is in the caller's workspace. Control: the person who
    started it, or an agent manager."""
    ws = await agents.in_workspace(db, p, "agent.use")
    if isinstance(run_id, int):
        run = await agents.oce("runs.by_number", {"workspace_id": str(ws), "number": run_id})
    else:
        run = await agents.oce("runs.get", {"run_id": str(run_id)})
    if run.get("workspace_id") != str(ws):
        raise HTTPException(404, "run not found")
    if (issue_id := (run.get("trigger") or {}).get("issue_id")) is not None:
        i, t = await access.issue(db, p, uuid.UUID(issue_id))
        await authz.check(db, p, "issue.read", authz.issue(i, t))
    elif not await _own_or_manager(db, p, ws, run):  # a private chat (no issue)
        raise HTTPException(404, "run not found")
    if control and (run.get("trigger") or {}).get("by") != str(p.user_id):
        await authz.check(db, p, "agent.manage", authz.workspace(ws))
    return run


LIST_SIZE, PAGE = 50, 200  # runs per list; oce-svc page size (its max)


@router.post("/runs", status_code=202)
async def create_run(
    body: RunIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    """A `conversation` sent here is the caller's own label: it is stored as `<caller id>:api:<value>`, so it can
    never be the conversation of a chat (`<user id>:chat:<id>`, chat_turn.py), another person's or the caller's
    own. oce-svc gives a run the earlier turns of its conversation: a free value could read someone's chat."""
    if body.conversation:
        body = body.model_copy(update={"conversation": f"{p.user_id}:api:{body.conversation}"})
    return await start_run(db, p, body)


@router.get("/runs")
async def list_runs(
    issue_id: uuid.UUID | None = None,
    agent_key: str | None = None,
    status: str | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    ws = await agents.in_workspace(db, p, "agent.use")
    if issue_id:
        i, t = await access.issue(db, p, issue_id)
        await authz.check(db, p, "issue.read", authz.issue(i, t))
    params = {"workspace_id": str(ws), "issue_id": str(issue_id) if issue_id else None, "agent_key": agent_key,
              "status": status}  # fmt: skip
    if issue_id:
        return await agents.oce("runs.list", {k: v for k, v in params.items() if v})
    # Private chats are filtered in oce-svc (before its limit); issue runs need issue.read here, so read pages
    # until LIST_SIZE are visible.
    viewer = None if await agents.is_admin(db, p, ws) else str(p.user_id)
    out: list[dict] = []
    readable: dict[str, bool] = {}
    ids: set[str] = set()
    for offset in range(0, PAGE * 5, PAGE):
        page = await agents.oce("runs.list", {k: v for k, v in params.items() if v}
                                | {"viewer": viewer, "limit": PAGE, "offset": offset})  # fmt: skip
        for r in page:
            if r["id"] in ids:  # offset paging: a run started between two pages shifts one row onto the next
                continue
            ids.add(r["id"])
            iid = (r.get("trigger") or {}).get("issue_id")
            if iid and iid not in readable:
                readable[iid] = await _can_read(db, p, r)
            if not iid or readable[iid]:
                out.append(r)
        if len(out) >= LIST_SIZE or len(page) < PAGE:
            break
    return out[:LIST_SIZE]


async def _own_or_manager(db: AsyncSession, p: Principal, ws: uuid.UUID, run: dict) -> bool:
    """Chats without an issue are private: the person who started them, or an agent manager."""
    return (run.get("trigger") or {}).get("by") == str(p.user_id) or await agents.is_admin(db, p, ws)


async def _can_read(db: AsyncSession, p: Principal, run: dict) -> bool:
    i = await db.get(Issue, uuid.UUID(run["trigger"]["issue_id"]))
    t = await db.get(Team, i.team_id) if i else None
    return bool(i and await authz.allowed(db, p, "issue.read", authz.issue(i, t)))


@router.get("/runs/by-number/{number}")
async def get_run_by_number(
    number: int = Path(ge=1), p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    """A run by its public number ("Run #12", R79), same answer as `GET /runs/{run_id}`."""
    return await owned_run(db, p, number)


@router.get("/runs/{run_id}")
async def get_run(
    run_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    return await owned_run(db, p, run_id)


@router.get("/runs/{run_id}/stream")
async def stream_run(
    run_id: uuid.UUID,
    request: Request,
    since: int | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """SSE: every event after `since` / `Last-Event-ID`, then live. Reconnect with the last `id:` you saw."""
    await owned_run(db, p, run_id)
    after = request.headers.get("last-event-id") or (str(since) if since is not None else "0")
    return StreamingResponse(relay(run_id, after), media_type="text/event-stream", headers=SSE_HEADERS)


async def relay(run_id: uuid.UUID, after: str = "0"):
    url = f"{settings().oce_svc_url.rstrip('/')}/v1/runs/{run_id}/events"
    headers = {**clients.oce().headers, "Last-Event-ID": after}  # carries the service token when set
    try:
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(None, connect=5)) as c,
            c.stream("GET", url, headers=headers) as r,
        ):
            if r.status_code != 200:
                yield f"event: error\ndata: {json.dumps(f'oce-svc answered {r.status_code}')}\n\n".encode()
                return
            async for chunk in r.aiter_raw():
                yield chunk
    except httpx.HTTPError:
        yield b'event: error\ndata: "oce-svc unreachable; reconnect to resume"\n\n'


@router.post("/runs/{run_id}/control")
async def control_run(
    run_id: uuid.UUID, body: ControlIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    await owned_run(db, p, run_id, control=True)
    return await agents.oce(
        "runs.control", {"run_id": str(run_id), "action": body.action, "by": str(p.user_id)}
    )


@router.post("/runs/{run_id}/messages")
async def message_run(
    run_id: uuid.UUID, body: MessageIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    """Insert a message into a live run: steers the current turn (Codex) or becomes the next turn."""
    await owned_run(db, p, run_id, control=True)
    return await agents.oce("runs.message", {"run_id": str(run_id), "text": body.text, "by": str(p.user_id)})


@router.post("/runs/{run_id}/approvals/{approval_id}")
async def approve_run(
    run_id: uuid.UUID,
    approval_id: uuid.UUID,
    body: ApprovalIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """A person answers a sandbox approval (a command or a file change the agent wants to make)."""
    run = await owned_run(db, p, run_id, control=True)
    if issue_id := (run.get("trigger") or {}).get("issue_id"):
        i, t = await access.issue(db, p, uuid.UUID(issue_id))
        await authz.check(db, p, "issue.update", authz.issue(i, t))
    params = {
        "run_id": str(run_id),
        "approval_id": str(approval_id),
        "decision": body.decision,
        "by": str(p.user_id),
    }
    return await agents.oce("runs.approve", params)
