"""Agent proposals (R32, R90): an agent designs a new agent, a person accepts or rejects it.

No agent is built in (R89), so a workspace admin ticks "May design new agents" on an agent (the oce-svc registry
flag `can_propose_agents`). "Ask" in the frontend asks `GET /agent-proposals/designer` for that agent and chats
with it like with any other; its tool `agents_propose` writes the proposal in oce-svc. Accept runs the normal
create (agents.py `_save`), so the new agent is in OpenClaw Enterprise like any other.

The routes are on the agents router (same prefix, tag and NON_AGENTIC gate); agents.py imports this module.
"""

import uuid

from fastapi import Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..middleware.principal import Principal, current
from ..models import Team, User
from ..schemas import AgentIn, AgentOut, DesignerOut
from ..utils import access
from ..utils.errors import conflict, not_found
from . import agent_pick, agents

router = agents.router


@router.get("/agent-proposals/designer")
async def designer(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> DesignerOut:
    """The agent "Ask" chats with: the workspace's oldest active agent that an admin ticked "May design new
    agents" on and that can chat. 409 with a plain text when there is none."""
    ws = await agents.in_workspace(db, p, "agent.use")
    return DesignerOut(agent_key=await agent_pick.pick(db, ws, "design"))


@router.get("/agent-proposals")
async def list_proposals(
    status: str | None = "pending", p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    ws = await agents.in_workspace(db, p, "agent.use")
    return await agents.oce("agent_proposals.list", {"workspace_id": str(ws), "status": status})


async def _proposal(
    db: AsyncSession, p: Principal, proposal_id: uuid.UUID, accept: bool
) -> tuple[uuid.UUID, dict, list[Team]]:
    """The proposal, if it is in the caller's workspace, and its teams. A model wrote team_ids, so they may be
    wrong: accept refuses them (422) rather than create the agent with fewer teams; reject skips them, so a bad
    proposal can always be cleared (admins: any; team owners: one naming only their teams)."""
    ws = await agents.in_workspace(db, p, "agent.use")
    prop = await agents.oce("agent_proposals.get", {"proposal_id": str(proposal_id)})
    if prop.get("workspace_id") != str(ws):
        raise not_found("proposal")
    teams, bad = [], []
    for raw in prop.get("team_ids") or []:
        try:
            t = await access.team(db, p, uuid.UUID(str(raw)))
        except ValueError, HTTPException:
            t = None
        if t is None or t.workspace_id != ws:
            bad.append(str(raw)[:40])
        else:
            teams.append(t)
    if accept and bad:
        raise HTTPException(
            422, f"the proposal names teams that are not in this workspace ({', '.join(bad)}): reject it"
        )
    if accept or not await agents.is_admin(db, p, ws):
        await agents.may_create(db, p, ws, teams, None)
    return ws, prop, teams


@router.post("/agent-proposals/{proposal_id}/accept")
async def accept_proposal(
    proposal_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentOut:
    """Creates the proposed agent through the normal create flow (same Cedar checks, same errors as PUT /agents),
    so it is in OpenClaw Enterprise like any other. It never gets "May design new agents" by itself. 422: the
    proposal names a team of another workspace, or holds a field no agent can have (reject it). The proposal
    is marked accepted just before the commit. If decide fails, no users row is saved, oce-svc takes the agent
    out again and accept can be retried; if the commit fails after decide, the proposal is 'accepted' with no
    agent, and accept finishes it."""
    _, prop, teams = await _proposal(db, p, proposal_id, accept=True)
    status = prop.get("status") or "pending"
    if status not in ("pending", "accepted"):  # accepted with no agent = an accept that failed after decide
        raise conflict(f"this proposal was {status}")
    if await db.scalar(select(User.id).where(User.agent_key == prop["key"])):
        raise conflict(
            f"an agent '{prop['key']}' already exists: reject this proposal or ask for another key"
        )
    try:
        body = AgentIn(key=prop["key"], name=prop["name"], description=prop.get("description") or "",
                       profile=prop.get("profile") or None, harness_key=prop.get("harness_key") or "chat-safe",
                       skills=prop.get("skills") or [], team_ids=[t.id for t in teams], create=True)  # fmt: skip
    except ValidationError:  # a model wrote it: a field in a shape no agent can have is not a server error
        raise HTTPException(422, "the proposal is not valid: reject it") from None
    saved = await agents._save(db, p, body, flag=False)

    async def decide() -> None:
        if status == "pending":
            params = {"proposal_id": str(proposal_id), "decision": "accepted", "by": str(p.user_id)}
            await agents.oce("agent_proposals.decide", params)

    return await agents._finish(db, p, saved, {"agent": body.key, "proposal": str(proposal_id)}, decide)


@router.post("/agent-proposals/{proposal_id}/reject")
async def reject_proposal(
    proposal_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    await _proposal(db, p, proposal_id, accept=False)
    return await agents.oce("agent_proposals.decide", {"proposal_id": str(proposal_id), "decision": "rejected",
                                                        "by": str(p.user_id)})  # fmt: skip
