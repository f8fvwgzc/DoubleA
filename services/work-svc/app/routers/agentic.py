"""Agentic features. Every route here is off when NON_AGENTIC=TRUE.

work-svc is the only door from the UI: it checks auth/roles, gathers work data, then calls
oce-svc (JSON-RPC for request/response, REST SSE for the chat stream).
"""
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from doublea_common.jsonrpc import RpcError

from .. import access
from ..auth import roles as R
from ..auth.deps import Principal, agentic_enabled, require
from ..clients import graph_sync, node, edge, oce
from ..config import settings
from ..db import get_db
from ..models import Comment, Project, Task, User
from ..schemas import AcceptProposalsIn, ChatIn, ProposeOut, TaskOut

router = APIRouter(prefix="/api/v1/agentic", tags=["agentic"], dependencies=[Depends(agentic_enabled)])


async def _oce(method: str, params: dict) -> Any:
    try:
        return await oce.call(method, params)
    except RpcError as e:
        raise HTTPException(502 if e.code < -32000 else 400, f"oce-svc: {e.message}") from e
    except httpx.HTTPError as e:
        raise HTTPException(503, f"oce-svc unreachable: {e}") from e


# ---------- registry: agents, skills, harness policies ----------
@router.get("/agents")
async def list_agents(_: Principal = Depends(require(R.AGENT_USE))) -> list[dict]:
    return await _oce("agents.list", {})


@router.put("/agents")
async def upsert_agent(body: dict, _: Principal = Depends(require(R.AGENT_MANAGE))) -> dict:
    return await _oce("agents.upsert", {"agent": body})


@router.get("/skills")
async def list_skills(_: Principal = Depends(require(R.AGENT_USE))) -> list[dict]:
    return await _oce("skills.list", {})


@router.put("/skills")
async def upsert_skill(body: dict, _: Principal = Depends(require(R.AGENT_MANAGE))) -> dict:
    return await _oce("skills.upsert", {"skill": body})


@router.get("/policies")
async def list_policies(_: Principal = Depends(require(R.AGENT_USE))) -> list[dict]:
    return await _oce("policies.list", {})


@router.put("/policies")
async def upsert_policy(body: dict, _: Principal = Depends(require(R.AGENT_MANAGE))) -> dict:
    return await _oce("policies.upsert", {"policy": body})


@router.get("/status")
async def status(_: Principal = Depends(require(R.AGENT_USE))) -> dict:
    return await _oce("system.status", {})


# ---------- task proposals from an issue ----------
@router.post("/issues/{issue_id}/propose-tasks")
async def propose_tasks(
    issue_id: uuid.UUID,
    agent_key: str = "planner",
    p: Principal = Depends(require(R.AGENT_USE)),
    db: AsyncSession = Depends(get_db),
) -> ProposeOut:
    i, t = await access.issue(db, p, issue_id)
    project = await db.get(Project, i.project_id)
    rows = (
        await db.execute(
            select(Comment.body, User.name, Comment.agent_key)
            .outerjoin(User, User.id == Comment.author_id)
            .where(Comment.issue_id == i.id)
            .order_by(Comment.created_at)
        )
    ).all()
    existing = list((await db.execute(select(Task.title).where(Task.issue_id == i.id))).scalars())
    ctx = {
        "identifier": i.identifier,
        "title": i.title,
        "description": i.description or "",
        "status": i.status.value,
        "priority": i.priority,
        "estimate": i.estimate,
        "project": project.name if project else None,
        "team": t.name,
        "estimate_scale": t.estimate_type.value,
        "estimate_options": access.estimate_options(t),
        "comments": [{"author": name or f"agent:{ak}", "body": body} for body, name, ak in rows],
        "existing_tasks": existing,
    }
    res = await _oce("tasks.propose", {"agent_key": agent_key, "issue": ctx})
    return ProposeOut.model_validate(res)


@router.post("/issues/{issue_id}/accept-tasks", status_code=201)
async def accept_tasks(
    issue_id: uuid.UUID,
    body: AcceptProposalsIn,
    p: Principal = Depends(require(R.ISSUE_WRITE)),
    db: AsyncSession = Depends(get_db),
) -> list[TaskOut]:
    i, t = await access.issue(db, p, issue_id)
    opts = access.estimate_options(t)
    created = []
    for n, tp in enumerate(body.tasks):
        est = tp.estimate if tp.estimate in opts else None
        task = Task(issue_id=i.id, title=tp.title, description=tp.description, estimate=est, source="agent", agent_key=body.agent_key, sort_order=n)
        db.add(task)
        created.append(task)
    await db.commit()
    graph_sync(
        [node("Task", x.id, title=x.title, status=x.status, source="agent") for x in created],
        [edge("Task", x.id, "PART_OF", "Issue", i.id) for x in created],
    )
    return [TaskOut.model_validate(x) for x in created]


# ---------- task execution (Codex harness via OpenClaw) ----------
@router.post("/tasks/{task_id}/execute")
async def execute_task(task_id: uuid.UUID, agent_key: str = "coder", p: Principal = Depends(require(R.AGENT_USE)), db: AsyncSession = Depends(get_db)) -> dict:
    task, i, _ = await access.task(db, p, task_id)
    return await _oce("tasks.execute", {"agent_key": agent_key, "task": {"id": str(task.id), "title": task.title, "description": task.description or "", "issue": i.identifier}})


# ---------- real-time chat (SSE stream) ----------
@router.post("/chat")
async def chat(body: ChatIn, p: Principal = Depends(require(R.AGENT_USE)), db: AsyncSession = Depends(get_db)):
    context = None
    if body.issue_id:
        i, _ = await access.issue(db, p, body.issue_id)
        context = f"Current issue {i.identifier}: {i.title}\n{i.description or ''}\nStatus: {i.status.value}, priority: {i.priority}"
    payload = {
        "agent_key": body.agent_key,
        "message": body.message,
        "session": f"{p.user.id}:{body.conversation_id}",
        "user_name": p.user.name,
        "context": context,
    }
    url = settings().oce_svc_url.rstrip("/") + "/v1/chat/stream"

    async def relay():
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as c:
                async with c.stream("POST", url, json=payload) as r:
                    if r.status_code != 200:
                        detail = (await r.aread()).decode(errors="replace")[:500]
                        yield f"event: error\ndata: {detail}\n\n".encode()
                        return
                    async for chunk in r.aiter_raw():
                        yield chunk
        except httpx.HTTPError as e:
            yield f"event: error\ndata: oce-svc unreachable: {e}\n\n".encode()

    return StreamingResponse(relay(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
