"""Agent tools on the work-svc JSON-RPC door (R33, specs/agent-runs.md §3). Only oce-svc calls these.

Every method takes the run token (utils/run_tokens.py), turns it into the agent as Cedar principal and asks Cedar
for the action on the resource — on every call. The agent must also still be an active member of the workspace.
A run may only touch the workspace its token names. NON_AGENTIC=TRUE → -32003 for all of them.

One method takes no run token: `agents.home`, the list oce-svc's reconcile follows (R90). It checks the flag itself.
"""

import asyncio
import io
import uuid

from sqlalchemy import or_, select
lazy from doublea_common.jsonrpc import FORBIDDEN, RpcError

from .. import events
from ..config import settings
from ..db import SessionLocal
from ..middleware import authz
from ..middleware.principal import Principal, for_agent, for_person
from ..models import (
    Artifact,
    Comment,
    Issue,
    Project,
    Repository,
    Team,
    User,
    UserKind,
    Visibility,
    WorkspaceMember,
)
from ..schemas import ArtifactOut, CommentOut
from ..utils import github, run_tokens
from ..utils.storage import storage
from .agents import ORCHESTRATOR
from .rpc import rpc

ARTIFACT_KINDS = {"report", "patch", "code", "log", "file", "pull_request"}
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024


async def _agent(db, token: str) -> tuple[Principal, run_tokens.RunClaims]:
    c = run_tokens.verify(token)
    agent = await db.get(User, c.agent_id)
    ap = await for_agent(db, agent, c.workspace_id) if agent else None
    if ap is None:
        raise RpcError(FORBIDDEN, "the agent is not an active member of this workspace")
    return ap, c


async def _issue(db, ap: Principal, issue_id: str, action: str) -> tuple[Issue, Team]:
    i = await db.get(Issue, uuid.UUID(issue_id))
    t = await db.get(Team, i.team_id) if i else None
    if i is None or t.workspace_id != ap.workspace_id:
        raise RpcError(-32004, "issue not found in this workspace")
    if not await authz.allowed(db, ap, action, authz.issue(i, t)):
        raise RpcError(FORBIDDEN, f"Cedar denied '{action}'")
    return i, t


def _issue_out(i: Issue) -> dict:
    ids = {k: str(v) if v else None for k, v in (("assignee_id", i.assignee_id), ("iteration_id", i.iteration_id),
                                                  ("milestone_id", i.milestone_id))}  # fmt: skip
    return {"id": str(i.id), "identifier": i.identifier, "title": i.title, "description": i.description,
            "status": i.status.value, "priority": i.priority, "estimate": i.estimate,
            "project_id": str(i.project_id), "team_id": str(i.team_id), **ids,
            "due_date": str(i.due_date) if i.due_date else None,
            "labels": [{"id": str(lb.id), "name": lb.name} for lb in i.labels]}  # fmt: skip


@rpc.method("issues.get")
async def agent_issue(run_token: str, issue_id: str) -> dict:
    async with SessionLocal() as db:
        ap, _ = await _agent(db, run_token)
        i, _ = await _issue(db, ap, issue_id, "issue.read")
        return _issue_out(i)


@rpc.method("issues.list")
async def agent_issues(run_token: str, query: str | None = None, project_id: str | None = None,
                       status: str | None = None, limit: int = 20) -> list[dict]:  # fmt: skip
    """Issues this agent may read (one batched Cedar call), newest first."""
    async with SessionLocal() as db:
        ap, _ = await _agent(db, run_token)
        q = (
            select(Issue, Team)
            .join(Team, Team.id == Issue.team_id)
            .where(Team.workspace_id == ap.workspace_id)
        )
        if query:
            q = q.where(or_(Issue.title.ilike(f"%{query}%"), Issue.identifier.ilike(f"%{query}%")))
        if project_id:
            q = q.where(Issue.project_id == uuid.UUID(project_id))
        if status:
            q = q.where(Issue.status == status)
        rows = list(await db.execute(q.order_by(Issue.created_at.desc()).limit(max(1, min(limit, 50)) * 3)))
        ok = await authz.keep(db, ap, "issue.read", rows, lambda r: authz.issue(r[0], r[1]))
        return [_issue_out(i) for i, _ in ok[: max(1, min(limit, 50))]]


@rpc.method("issues.add_agent_comment")
async def agent_comment(run_token: str, issue_id: str, body: str) -> dict:
    async with SessionLocal() as db:
        ap, claims = await _agent(db, run_token)
        i, t = await _issue(db, ap, issue_id, "comment.create")
        # R86: the person who started the run must be allowed too (tokens from before R86 carry no `by`)
        if claims.by:
            person = await for_person(db, claims.by, ap.workspace_id)
            if person is None or not await authz.allowed(db, person, "comment.create", authz.issue(i, t)):
                raise RpcError(FORBIDDEN, "Cedar denied 'comment.create' for the person who started this run")
        c = Comment(issue_id=i.id, author_id=ap.user_id, body=body[:20_000])
        db.add(c)
        await db.flush()
        out = CommentOut.model_validate(c)
        await events.commit(
            db, ap, ws_id=t.workspace_id, entity="comment", entity_id=c.id, action="created", data=out
        )
        return {"id": str(c.id)}


@rpc.method("artifacts.create")
async def agent_artifact(run_token: str, issue_id: str, title: str, body: str, kind: str = "report",
                         run_id: str | None = None, content_type: str = "text/markdown") -> dict:  # fmt: skip
    """Save an agent output on an issue (team visibility, never public; R13). Body goes to MinIO."""
    if kind not in ARTIFACT_KINDS:
        raise RpcError(-32602, f"kind must be one of {sorted(ARTIFACT_KINDS)}")
    data = body.encode()[:MAX_ARTIFACT_BYTES]
    async with SessionLocal() as db:
        ap, c = await _agent(db, run_token)
        i, t = await _issue(db, ap, issue_id, "artifact.create")
        a = Artifact(workspace_id=t.workspace_id, team_id=t.id, project_id=i.project_id, issue_id=i.id,
                     agent_id=ap.user_id, kind=kind, title=title[:300], content_type=content_type,
                     size=len(data), visibility=Visibility.team)  # fmt: skip
        db.add(a)
        await db.flush()
        a.object_key = f"artifacts/{t.workspace_id}/{a.id}"
        await asyncio.to_thread(storage().put_object, a.object_key, io.BytesIO(data), len(data), content_type)
        await db.flush()
        out = ArtifactOut.model_validate(a)
        await events.commit(db, ap, ws_id=t.workspace_id, entity="artifact", entity_id=a.id, action="created",
                            changes={"run_id": run_id or str(c.run_id)}, data=out)  # fmt: skip
        return {"id": str(a.id)}


@rpc.method("secrets.run_credentials")
async def run_credentials(run_token: str, repository_id: str) -> dict:
    """A code run's GitHub access (R34): a token for this one repository, contents + pull requests, ~1 h.
    Cedar: the agent needs `tool.fs_write` on the run's project, and the repository must belong to that project's
    team. oce-svc uses it on the host for clone/push/PR; it never enters the sandbox."""
    from .sync import secrets_github_token  # the shared App-token path (Organization settings or .env)

    async with SessionLocal() as db:
        ap, c = await _agent(db, run_token)
        repo = await db.get(Repository, uuid.UUID(repository_id))
        pr = await db.get(Project, c.project_id) if c.project_id else None
        t = await db.get(Team, pr.team_id) if pr else None
        if repo is None or repo.workspace_id != c.workspace_id:
            raise RpcError(-32004, "repository not found in this workspace")
        if pr is None or (repo.team_id and repo.team_id != t.id):
            raise RpcError(FORBIDDEN, "the run's project does not own this repository")
        if not await authz.allowed(db, ap, "tool.fs_write", authz.project(pr, t)):
            raise RpcError(FORBIDDEN, "Cedar denied 'tool.fs_write' on the project")
        full_name, branch = repo.full_name, repo.default_branch or "main"
    tok = await secrets_github_token(str(c.workspace_id), full_name, access="write")
    return {"github": {"token": tok["token"], "expires_at": tok["expires_at"], "repo": full_name,
                       "default_branch": branch, "host": "github.com", "api": github.api_url()}}  # fmt: skip


@rpc.method("agents.home")
async def agents_home(workspace_id: str | None = None) -> list[dict]:
    """oce-svc's reconcile (R90): every agent user, its home workspace (its first membership, as `agents.at_home`)
    and whether it is active. With `workspace_id`: only the agents at home there. A new session reads committed
    rows only, so an agent whose save is still open is not listed. The reserved key `orchestrator` is never
    listed (R89: no built-in agent), so oce-svc disables a registry row left from before. NON_AGENTIC=TRUE: -32003.
    """
    if settings().non_agentic:
        raise RpcError(FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")
    try:
        only = uuid.UUID(workspace_id) if workspace_id else None
    except ValueError:
        raise RpcError(-32602, "workspace_id must be a uuid") from None
    q = (
        select(User.agent_key, WorkspaceMember.workspace_id, User.id, User.is_active)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(User.kind == UserKind.agent, User.agent_key.is_not(None), User.agent_key != ORCHESTRATOR)
        .order_by(User.agent_key, WorkspaceMember.created_at, WorkspaceMember.id)
    )
    async with SessionLocal() as db:
        rows = (await db.execute(q)).all()
    out, seen = [], set()
    for key, ws, user_id, active in rows:
        if key in seen:  # a later membership (an invite into another workspace) is not its home
            continue
        seen.add(key)
        if only is None or ws == only:
            out.append(
                {"key": key, "workspace_id": str(ws), "user_id": str(user_id), "is_active": bool(active)}
            )
    return out
