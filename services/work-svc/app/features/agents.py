"""Agents are users (R23), their rules come from Cedar (R24), and each one is an OpenClaw Enterprise Agent (R90).

Create flow: frontend -> F5 ingress -> work-svc (Cedar `agent.manage` on the workspace, or `agent.create` on
every team it joins: team owners, R46) -> reserve the `users` row (kind = agent; unique key, 409 on a clash) ->
home workspace member, name, teams (flushed, not committed) -> oce-svc `agents.upsert` (registry, versioned
prompt, the Agent in OCE; `new: true` when the users row was made in this request) as the last step -> commit. All three places or none: when oce-svc says no, nothing is
committed here; when the request fails after oce-svc took a new agent, `agents.disable` takes it out again (best
effort; oce-svc's reconcile asks the RPC `agents.home` and repairs the rest). An agent has one home workspace, its
first membership (`at_home`). From there an agent joins teams and projects like a person, and Cedar
(policies/agent.cedar) decides what it may do. A workspace starts with no agents (R89): nothing is seeded, and
callers that name no agent ask agent_pick.py. The key `orchestrator` is reserved; agent proposals (R32) are
designed by an agent an admin ticked "May design new agents" on (`can_propose_agents`).
"""

import asyncio
import logging
import uuid
from typing import Any, NamedTuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
lazy import httpx
lazy from doublea_common.jsonrpc import RpcError

from .. import events
from ..db import get_db
from ..middleware import authz, cedar
from ..middleware.principal import Principal, current, for_agent
from ..models import Project, Role, Team, TeamMember, TeamRole, User, UserKind, WorkspaceMember
from ..schemas import AgentDetailOut, AgentIn, AgentOce, AgentOut, AgentRules, EnhanceIn, UserOut
from ..utils import access, clients
from ..utils.errors import conflict, not_found
from ..utils.flags import agentic_enabled

log = logging.getLogger("agents")
router = APIRouter(prefix="/api/v1/agentic", tags=["agents"], dependencies=[Depends(agentic_enabled)])
OCE_FIELDS = ("key", "name", "description", "instructions", "profile", "harness_key", "skills",
              "model", "effort")  # fmt: skip
KEPT_WHEN_NOT_SENT = {"model", "effort"}  # oce-svc keeps the stored value of a field that is missing
ORCHESTRATOR = "orchestrator"  # reserved: nobody may create, edit or disable this key (R32, R89)
RESERVED = f"the key '{ORCHESTRATOR}' is reserved: pick another key"
# oce-svc JSON-RPC errors -> HTTP (docs/api.md there): bad params, forbidden, not found, conflict, OpenAI not set up.
RPC_STATUS = {-32602: 400, -32003: 403, -32004: 404, -32009: 409, -32012: 400, -32013: 503}  # 503: try again
# -32013 for an agent that was not active before: oce-svc's own sentence is the 503 text; this is the fallback.
OCE_DOWN, NOT_CREATED = -32013, "OpenClaw Enterprise is not reachable: the agent was not created"
NO_AGENT, TAKEN = -32004, "'{key}' is taken: pick another key"
FLAG_DENIED = "Cedar denied 'agent.manage' (only workspace admins set 'May design new agents')"
UNDO_WAIT_S = 20  # how long a failed save waits for its best-effort `agents.disable`
WAIT_SLACK_S = 20  # how much longer than oce-svc's own wait (`timeout_s`) the client of that call waits


class OceError(HTTPException):
    """An oce-svc JSON-RPC error as an HTTP error. `code` and `message` keep what oce-svc sent, for a caller
    that answers one case in its own words."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(RPC_STATUS.get(code, 502), f"oce-svc: {message}")
        self.code, self.message = code, message


class Saved(NamedTuple):
    """What `_save` did. `fresh`: the agent was not active before (new, or disabled until now), so a failure
    after this point must take it out of oce-svc and OCE again."""

    ws: uuid.UUID
    user: User
    oce: AgentOce | None = None  # what oce-svc said about the Agent in OpenClaw Enterprise
    fresh: bool = False


async def oce(method: str, params: dict) -> Any:
    """work-svc is the only caller of oce-svc (JSON-RPC). A call that tells oce-svc how long to wait (`timeout_s`,
    as `runs.wait` does) gets a client that outlives that wait; every other call the usual one (120 s)."""
    try:
        wait = params.get("timeout_s")
        client = clients.oce(float(wait) + WAIT_SLACK_S) if wait else clients.oce()
        return await client.call(method, params)
    except RpcError as e:
        raise OceError(e.code, e.message) from e
    except httpx.HTTPError as e:
        raise HTTPException(503, f"oce-svc unreachable: {e}") from e


async def find(db: AsyncSession, ws_id: uuid.UUID, key: str) -> User:
    """The agent with this key whose home is this workspace (an invite elsewhere gives no control over it)."""
    agent = await db.scalar(
        select(User)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(User.agent_key == key, User.kind == UserKind.agent, WorkspaceMember.workspace_id == ws_id)
    )
    if not agent or not await at_home(db, agent, ws_id):
        raise not_found(f"agent '{key}' in this workspace")
    return agent


async def at_home(db: AsyncSession, u: User, ws_id: uuid.UUID) -> bool:
    """Agent keys are global (users.agent_key, the oce-svc registry), so an agent belongs to one workspace: the one
    it was created in, its first membership. A later membership (say, a member invite by its email) does not move
    it. An orchestrator row is at home everywhere; nothing creates one since R89, and the RPC `agents.home` leaves
    an old row out, so oce-svc disables it (R90)."""
    if u.agent_key == ORCHESTRATOR:
        return True
    first = await db.scalar(
        select(WorkspaceMember.workspace_id)
        .where(WorkspaceMember.user_id == u.id)
        .order_by(WorkspaceMember.created_at, WorkspaceMember.id)
        .limit(1)
    )
    return first == ws_id


async def rules_for(
    db: AsyncSession, agent: User, ws_id: uuid.UUID, scope: tuple[Project, Team] | None = None
) -> dict:
    """Cedar's answer for this agent as principal: allowed tools and actions."""
    return await authz.rules(db, await as_principal(db, agent, ws_id), scope)


async def as_principal(db: AsyncSession, agent: User, ws_id: uuid.UUID) -> Principal:
    ap = await for_agent(db, agent, ws_id)
    if ap is None:
        raise HTTPException(409, f"agent '{agent.agent_key}' is disabled: pick another agent or enable it")
    return ap


async def _out(
    db: AsyncSession, u: User, ws_id: uuid.UUID, p: Principal | None = None, admin: bool | None = None,
    in_oce: AgentOce | None = None,
) -> AgentOut:  # fmt: skip
    role = await db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == ws_id, WorkspaceMember.user_id == u.id
        )
    )
    teams = await agent_teams(db, u, ws_id)
    can_edit = can_disable = False
    if p is not None and u.agent_key != ORCHESTRATOR:
        if admin is None:
            admin = await is_admin(db, p, ws_id)
        if admin:
            can_edit = can_disable = True
        elif u.created_by == p.user_id and u.is_active and teams:
            ctrl = [await controls(db, p, t) for t in teams]
            can_edit, can_disable = any(ctrl), all(ctrl)
    return AgentOut(user=UserOut.model_validate(u), role=role, team_ids=[t.id for t in teams],
                    can_edit=can_edit, can_disable=can_disable, oce=in_oce)  # fmt: skip


async def agent_teams(db: AsyncSession, u: User, ws_id: uuid.UUID) -> list[Team]:
    """The agent's teams in this workspace only."""
    rows = await db.execute(
        select(Team).join(TeamMember).where(TeamMember.user_id == u.id, Team.workspace_id == ws_id)
    )
    return list(rows.scalars())


async def is_admin(db: AsyncSession, p: Principal, ws: uuid.UUID) -> bool:
    return await authz.allowed(db, p, "agent.manage", authz.workspace(ws))


async def controls(db: AsyncSession, p: Principal, t: Team) -> bool:
    """May create agents for this team: its owners (agent.create)."""
    return await authz.allowed(db, p, "agent.create", authz.team(t))


async def in_workspace(db: AsyncSession, p: Principal, action: str) -> uuid.UUID:
    """Cedar check on the caller's active workspace; returns its id."""
    if not p.workspace_id:
        raise HTTPException(403, "pick a workspace role to use agents")
    await authz.check(db, p, action, authz.workspace(p.workspace_id))
    return p.workspace_id


async def may_create(
    db: AsyncSession, p: Principal, ws: uuid.UUID, teams: list[Team], u: User | None
) -> None:
    """Workspace admins (agent.manage) any agent; team owners (agent.create) agents they made, for their teams.
    Used to create (proposals) and to disable (every current team)."""
    if await is_admin(db, p, ws):
        return
    if not teams or (u is not None and u.created_by != p.user_id):
        raise HTTPException(
            403, "Cedar denied 'agent.manage' (team owners create agents for their own teams)"
        )
    for t in teams:
        await authz.check(db, p, "agent.create", authz.team(t))


@router.get("/agents")
async def list_agents(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> list[AgentOut]:
    ws = await in_workspace(db, p, "workspace.read")
    rows = await db.execute(
        select(User)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == ws, User.kind == UserKind.agent)
        .order_by(User.name)
    )
    admin = await is_admin(db, p, ws)
    return [await _out(db, u, ws, p, admin) for u in rows.scalars() if await at_home(db, u, ws)]


async def may_save(
    db: AsyncSession, p: Principal, ws: uuid.UUID, teams: list[Team], u: User | None, current: list[Team]
) -> list[Team]:
    """PUT rules (R46), the same as `can_edit`. Admins: anything. Team owners: agents they created that are still
    on a team they own; agent.create on every team they add; one team they own stays on the list. A team the
    agent already has and the caller cannot control may stay unchanged (the edit form sends it back).
    Returns the added teams."""
    have = {t.id for t in current}
    added = [t for t in teams if t.id not in have]
    if await is_admin(db, p, ws):
        return added
    if u is not None:
        if not u.is_active:
            raise HTTPException(409, f"'{u.agent_key}' is disabled: a workspace admin can enable it again")
        if u.created_by != p.user_id:
            raise HTTPException(403, "Cedar denied 'agent.manage' (team owners edit agents they created)")
        if not [t for t in current if await controls(db, p, t)]:
            raise HTTPException(403, "Cedar denied 'agent.create' (you own none of this agent's teams)")
    for t in added:
        await authz.check(db, p, "agent.create", authz.team(t))
    if not [t for t in teams if await controls(db, p, t)]:
        raise HTTPException(
            403, "Cedar denied 'agent.manage' (team owners keep their agents on a team they own)"
        )
    return added


@router.put("/agents")
async def save_agent(
    body: AgentIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentOut:
    """Create or update, here, in oce-svc and in OpenClaw Enterprise (R90). `oce` in the answer says how OCE took
    it. 400: OpenAI is not set up, or a model that is not enabled. 403: `can_propose_agents` from a caller who is
    not a workspace admin. 409: the key is taken or reserved; with `create: true` also when an agent of this
    workspace already has the key (nothing is overwritten). 503: OCE did not take a new agent, with oce-svc's
    reason; nothing was saved."""
    return await _finish(db, p, await _save(db, p, body), {"agent": body.key})


async def _save(db: AsyncSession, p: Principal, body: AgentIn, *, flag: bool | None = None) -> Saved:
    """Checks, then the users row (a new key is reserved first: users.agent_key is unique, so a parallel create of
    the same key waits, then gets 409, before either writes the global oce-svc registry), then name and teams,
    and oce-svc last: it makes the Agent in OCE, which no rollback here can undo. Flushes, never commits: if
    oce-svc says no, the request rolls back and nothing is saved. `flag` sets `can_propose_agents` whoever the
    caller is (accept a proposal: always false)."""
    ws = await in_workspace(db, p, "agent.use")
    teams = [await access.team(db, p, tid) for tid in body.team_ids]
    if body.key == ORCHESTRATOR:
        raise HTTPException(409, RESERVED)
    if body.can_propose_agents is not None and not await is_admin(db, p, ws):
        raise HTTPException(403, FLAG_DENIED)
    u = await db.scalar(select(User).where(User.agent_key == body.key))
    if u is not None and (u.kind != UserKind.agent or not await at_home(db, u, ws)):
        raise conflict(f"'{body.key}' is taken")
    if body.create and u is not None:  # "+ New agent" and accept: never an edit of the agent that has the key
        raise conflict(TAKEN.format(key=body.key))
    current = await agent_teams(db, u, ws) if u is not None else []
    for t in await may_save(db, p, ws, teams, u, current):
        await authz.check(db, p, "team.invite", authz.team(t))
    new, fresh = u is None, u is None or not u.is_active
    if new:
        u = User(email=f"{body.key}@agents.doublea.local", kind=UserKind.agent, agent_key=body.key,
                 auth_provider="agent", created_by=p.user_id, name=body.name)  # fmt: skip
        db.add(u)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise conflict(f"'{body.key}' is taken") from None
        db.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role=Role.member))  # its home
    u.name, u.description = body.name, body.description or None
    u.is_active = True  # only admins get here with a disabled agent (may_save): their save re-enables it
    for t in teams:
        if not await db.scalar(
            select(TeamMember).where(TeamMember.team_id == t.id, TeamMember.user_id == u.id)
        ):
            db.add(TeamMember(team_id=t.id, user_id=u.id))
    await _drop_other_teams(db, p, ws, u, {t.id for t in teams})
    await db.flush()
    params = {"agent": registry_fields(body, flag), "workspace_id": str(ws), "created_by": str(p.user_id)}
    if new:  # no agent user had this key: oce-svc takes nothing over from a registry row a failed create left
        params["new"] = True
    try:
        res = await oce("agents.upsert", params)  # the last step before the commit
    except OceError as e:
        if e.code == OCE_DOWN and fresh:  # oce-svc put its registry back: nothing is saved anywhere
            raise HTTPException(503, e.message or NOT_CREATED) from e  # its own sentence says why
        raise  # an edit that oce-svc refused (it wrote nothing) keeps oce-svc's own reason
    return Saved(ws, u, oce_said(res), fresh)


def oce_said(res: Any) -> AgentOce | None:
    """oce-svc's `oce` object of a save, as the answer carries it. Never raises: the save is already done."""
    said = res.get("oce") if isinstance(res, dict) else None
    if not isinstance(said, dict):
        return None
    reason = said.get("reason")
    return AgentOce(state=str(said.get("state") or "absent"), synced=bool(said.get("synced")),
                    reason=str(reason) if reason else None)  # fmt: skip


def registry_fields(body: AgentIn, flag: bool | None = None) -> dict:
    """What `agents.upsert` gets. A model or effort the caller did not send, and a flag that is null, are left
    out: oce-svc keeps the stored value (a new agent gets the workspace default and no flag)."""
    not_sent = KEPT_WHEN_NOT_SENT - body.model_fields_set
    agent = body.model_dump(include=set(OCE_FIELDS) - not_sent, mode="json")
    if flag is None:
        flag = body.can_propose_agents  # `_save` let only a workspace admin send a value
    return agent if flag is None else agent | {"can_propose_agents": flag}


async def _finish(db: AsyncSession, p: Principal, s: Saved, changes: dict, before=None) -> AgentOut:
    """The answer, `before()` when given, then the commit. If any of it fails after oce-svc took an agent that
    was not active before, `agents.disable` takes it out of oce-svc and OCE again (best effort: oce-svc's
    reconcile repairs what this misses), and the error goes on."""
    try:
        out = await _out(db, s.user, s.ws, p, in_oce=s.oce)
        if before is not None:
            await before()
        await events.commit(db, p, ws_id=s.ws, entity="member", entity_id=s.user.id, action="updated",
                            changes=changes, data=out)  # fmt: skip
    except Exception:
        if s.fresh:
            await _undo(s)
        raise
    return out


async def _undo(s: Saved) -> None:
    key = s.user.agent_key
    try:
        async with asyncio.timeout(UNDO_WAIT_S):
            await oce("agents.disable", {"key": key, "workspace_id": str(s.ws)})
    except Exception as e:  # noqa: BLE001  (the first error is the one the caller gets)
        log.warning("agent '%s' was not saved, and oce-svc could not take it out again: %s", key, e)


async def _drop_other_teams(
    db: AsyncSession, p: Principal, ws: uuid.UUID, u: User, keep: set[uuid.UUID]
) -> None:
    """PUT replaces the team list, but only where the caller decides: workspace admins any team, team owners
    their own. A team the caller cannot see in the form (someone else's) stays."""
    admin = await is_admin(db, p, ws)
    rows = await db.execute(
        select(TeamMember, Team)
        .join(Team, Team.id == TeamMember.team_id)
        .where(TeamMember.user_id == u.id, Team.workspace_id == ws)
    )
    for tm, t in rows.all():
        if t.id not in keep and (admin or await controls(db, p, t)):
            await db.delete(tm)


@router.get("/agents/{key}")
async def get_agent(
    key: str, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentDetailOut:
    """One agent with its registry fields (description, harness, skills, profile, model, effort, the "May design
    new agents" flag) for the edit form."""
    ws = await in_workspace(db, p, "agent.use")
    u = await find(db, ws, key)
    a = await oce("agents.get", {"key": key})
    prompt = a.get("prompt") or {}
    return AgentDetailOut(**(await _out(db, u, ws, p)).model_dump(), description=a.get("description") or "",
                          harness_key=a.get("harness_key") or "chat-safe", skills=a.get("skills") or [],
                          profile=prompt.get("profile"), prompt_version=a.get("prompt_version") or 0,
                          status=a.get("status") or "active", model=a.get("model") or None,
                          effort=a.get("effort") or None,
                          can_propose_agents=bool(a.get("can_propose_agents")))  # fmt: skip


@router.post("/agents/enhance-prompt")
async def enhance_prompt(
    body: EnhanceIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    """Rough description -> structured profile + diff (R36). Nothing is saved. Costs model tokens, so only people
    who may create agents: workspace admins (agent.manage) or team owners (agent.create on a team they own).
    """
    ws = await in_workspace(db, p, "agent.use")
    if not await is_admin(db, p, ws):
        owned = (await db.execute(select(Team).join(TeamMember).where(
            TeamMember.user_id == p.user_id, TeamMember.role == TeamRole.owner, Team.workspace_id == ws))).scalars()  # fmt: skip
        if not [t for t in owned if await authz.allowed(db, p, "agent.create", authz.team(t))]:
            raise HTTPException(403, "Cedar denied 'agent.create' (workspace admins and team owners)")
    if body.key:  # the diff reads the agent's current prompt: only agents of this workspace
        await find(db, ws, body.key)
    params = body.model_dump() | {"workspace_id": str(ws)}
    return await oce("agents.enhance_prompt", params)


@router.delete("/agents/{key}", status_code=204)
async def delete_agent(key: str, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> None:
    """Disable: the user can no longer act (Cedar sees no active member), oce-svc refuses new runs and takes the
    Agent out of OpenClaw Enterprise (later, when OCE is down). History stays. A disable always succeeds here:
    when oce-svc is not reachable or has no such agent, its reconcile (it asks `agents.home`) does its part
    later."""
    ws = await in_workspace(db, p, "agent.use")
    if key == ORCHESTRATOR:  # before find: 409 whether or not an old orchestrator row exists
        raise HTTPException(409, RESERVED)
    u = await find(db, ws, key)
    await may_create(db, p, ws, await agent_teams(db, u, ws), u)
    u.is_active = False
    await db.flush()
    try:
        await oce("agents.disable", {"key": key, "workspace_id": str(ws)})  # last before the commit
    except OceError as e:  # first: an OceError is an HTTPException too
        if e.code != NO_AGENT:
            raise
        log.warning("disable '%s': oce-svc has no such agent; disabled in work-svc only", key)
    except HTTPException as e:
        if e.status_code != 503:
            raise
        log.warning("disable '%s': oce-svc is not reachable; its reconcile disables it there later", key)
    await events.commit(db, p, ws_id=ws, entity="member", entity_id=u.id, action="updated",
                        changes={"agent": key, "disabled": True})  # fmt: skip


@router.get("/agents/{key}/rules")
async def agent_rules(
    key: str,
    project_id: uuid.UUID | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> AgentRules:
    """What Cedar lets this agent do, in the workspace or in one project."""
    ws = await in_workspace(db, p, "agent.use")
    scope = await access.project(db, p, project_id) if project_id else None
    if scope:
        await authz.check(db, p, "project.read", authz.project(*scope))
    return AgentRules.model_validate(await rules_for(db, await find(db, ws, key), ws, scope))


@router.get("/policies")
async def policies(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    """The Cedar schema and policies every agent follows (read-only; change them in git)."""
    await in_workspace(db, p, "agent.use")
    return cedar.policy_files()


# The skill registry routes are in agent_skills.py (typed, with delete; R82).


@router.get("/status")
async def status(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> dict:
    """oce-svc status for the caller's workspace: its OpenClaw Enterprise agents only, never another's (R88)."""
    ws = await in_workspace(db, p, "agent.use")
    return await oce("system.status", {"workspace_id": str(ws)})


# Agent proposals (R32) and the designer route are in agent_proposals.py. They are on this router.
from . import agent_proposals  # noqa: E402, F401
