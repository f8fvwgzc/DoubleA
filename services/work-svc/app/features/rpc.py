"""JSON-RPC 2.0 for other services and agents (POST /rpc). Never routed by the ingress.

Agents ask Cedar here (R24): `authz.rules`, `authz.check`, `authz.policies`. Agent tools (issues, comments,
artifacts, run credentials) live in agent_rpc.py and take a run token; Cedar decides each call with the agent as
principal.
"""

import uuid

lazy from doublea_common.jsonrpc import JsonRpcServer, RpcError, service_guard

from ..config import settings
from ..db import SessionLocal
from ..middleware import authz, cedar
from ..middleware.principal import Principal, for_agent
from ..models import Issue, Project, Team, User

rpc = JsonRpcServer(guard=service_guard)  # SERVICE_RPC_TOKEN, when set


async def _agent(db, agent_id: str, ws_id: uuid.UUID) -> Principal:
    agent = await db.get(User, uuid.UUID(agent_id))
    ap = await for_agent(db, agent, ws_id) if agent else None
    if ap is None:
        raise RpcError(-32004, "agent not found in this workspace")
    return ap


async def _resource(db, kind: str, id: str) -> tuple[dict, uuid.UUID]:
    """A Cedar resource entity and its workspace, from (kind, id)."""
    if kind == "Issue" and (i := await db.get(Issue, uuid.UUID(id))):
        t = await db.get(Team, i.team_id)
        return authz.issue(i, t), t.workspace_id
    if kind == "Project" and (pr := await db.get(Project, uuid.UUID(id))):
        t = await db.get(Team, pr.team_id)
        return authz.project(pr, t), t.workspace_id
    if kind == "Workspace":
        return authz.workspace(uuid.UUID(id)), uuid.UUID(id)
    raise RpcError(-32004, f"{kind} {id} not found")


@rpc.method("system.config")
async def rpc_config() -> dict:
    return {"non_agentic": settings().non_agentic}


@rpc.method("authz.policies")
async def rpc_policies() -> dict[str, str]:
    """The Cedar schema and policies (the rules every agent follows)."""
    return cedar.policy_files()


@rpc.method("authz.rules")
async def rpc_rules(agent_id: str, workspace_id: str, project_id: str | None = None) -> dict:
    """What Cedar allows this agent: tools_allow / tools_deny / actions."""
    async with SessionLocal() as db:
        ap = await _agent(db, agent_id, uuid.UUID(workspace_id))
        scope = None
        if project_id and (pr := await db.get(Project, uuid.UUID(project_id))):
            scope = (pr, await db.get(Team, pr.team_id))
        return await authz.rules(db, ap, scope)


@rpc.method("authz.check")
async def rpc_check(agent_id: str, action: str, resource_type: str, resource_id: str) -> dict:
    async with SessionLocal() as db:
        resource, ws_id = await _resource(db, resource_type, resource_id)
        ap = await _agent(db, agent_id, ws_id)
        return {"allowed": await authz.allowed(db, ap, action, resource)}


router = rpc.router


# More methods on `rpc`: agent tools (run token) in agent_rpc.py and agent_actions.py (R86); sync.*, repositories.status, secrets.* in sync.py.
from . import agent_actions, agent_rpc, sync  # noqa: E402, F401
