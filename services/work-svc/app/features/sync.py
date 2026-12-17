"""Internal JSON-RPC for context-svc (R27, R28, R31). Registered on the same /rpc server as rpc.py.

sync.head / sync.events  catch-up: activity_log after a sync_id, with each entity's current snapshot
sync.export              full backfill for graph.rebuild, one kind at a time, keyset paged by id
repositories.status      context-svc reports indexing progress; the row changes and emits an event
secrets.github_token     short-lived, repo-scoped GitHub App installation token (R34; key stays here)
secrets.openai_key       the workspace's OpenAI key for OpenClaw Enterprise / Codex (oce-svc)
"""

import json
import uuid
from datetime import datetime

from sqlalchemy import func, select
lazy from doublea_common.jsonrpc import RpcError

from .. import events
from ..db import SessionLocal
from ..models import (
    ActivityLog,
    Artifact,
    Attachment,
    Comment,
    Issue,
    IssueRelation,
    Iteration,
    Label,
    Milestone,
    Project,
    ProjectMember,
    Repository,
    RepoStatus,
    SecretKind,
    Task,
    Team,
    TeamMember,
    User,
    View,
    Workspace,
    WorkspaceMember,
    WorkspaceSecret,
)  # fmt: skip
from ..schemas import (
    ArtifactOut,
    AttachmentOut,
    CommentOut,
    IterationOut,
    LabelOut,
    MemberOut,
    MilestoneOut,
    RelationOut,
    RepositoryOut,
    TaskOut,
    UserOut,
    ViewOut,
    WorkspaceOut,
)  # fmt: skip
from ..utils import secrets
from ..utils.context_sync import envelope
from .issues import outs as issue_outs
from .projects import outs as project_outs
from .rpc import rpc
from .teams import team_out
lazy from ..utils import github, openai_models

PLAIN = {"milestone": (Milestone, MilestoneOut), "iteration": (Iteration, IterationOut), "label": (Label, LabelOut),
         "relation": (IssueRelation, RelationOut), "task": (Task, TaskOut), "comment": (Comment, CommentOut),
         "view": (View, ViewOut), "attachment": (Attachment, AttachmentOut), "artifact": (Artifact, ArtifactOut),
         "repository": (Repository, RepositoryOut), "workspace": (Workspace, WorkspaceOut)}  # fmt: skip
VIA_ISSUE = [(Issue, "issue_id"), (Team, None)]
EXPORT = {
    "workspace": (Workspace, Workspace.id, []),
    "member": (WorkspaceMember, WorkspaceMember.workspace_id, []),
    "team": (Team, Team.workspace_id, []),
    "team_member": (TeamMember, Team.workspace_id, [(Team, TeamMember.team_id == Team.id)]),
    "project": (Project, Team.workspace_id, [(Team, Project.team_id == Team.id)]),
    "project_member": (ProjectMember, Team.workspace_id,
                       [(Project, ProjectMember.project_id == Project.id), (Team, Project.team_id == Team.id)]),
    "milestone": (Milestone, Team.workspace_id,
                  [(Project, Milestone.project_id == Project.id), (Team, Project.team_id == Team.id)]),
    "iteration": (Iteration, Team.workspace_id, [(Team, Iteration.team_id == Team.id)]),
    "label": (Label, Label.workspace_id, []),
    "issue": (Issue, Team.workspace_id, [(Team, Issue.team_id == Team.id)]),
    "relation": (IssueRelation, Team.workspace_id,
                 [(Issue, IssueRelation.issue_id == Issue.id), (Team, Issue.team_id == Team.id)]),
    "task": (Task, Team.workspace_id, [(Issue, Task.issue_id == Issue.id), (Team, Issue.team_id == Team.id)]),
    "comment": (Comment, Team.workspace_id,
                [(Issue, Comment.issue_id == Issue.id), (Team, Issue.team_id == Team.id)]),
    "view": (View, View.workspace_id, []),
    "attachment": (Attachment, Team.workspace_id,
                   [(Issue, Attachment.issue_id == Issue.id), (Team, Issue.team_id == Team.id)]),
    "artifact": (Artifact, Artifact.workspace_id, []),
    "repository": (Repository, Repository.workspace_id, []),
}  # fmt: skip


async def snapshot(db, entity: str, eid: uuid.UUID, ws_id: uuid.UUID, changes: dict) -> object | None:
    """The entity as it is now, in the same shape its live event carries."""
    if entity in PLAIN:
        model, out = PLAIN[entity]
        obj = await db.get(model, eid)
        return out.model_validate(obj) if obj else None
    if entity == "issue":
        i = await db.get(Issue, eid)
        return (await issue_outs(db, [i]))[0] if i else None
    if entity == "project":
        pr = await db.get(Project, eid)
        return (await project_outs(db, [pr]))[0] if pr else None
    if entity == "team":
        t = await db.get(Team, eid)
        return team_out(t) if t else None
    if entity == "member":
        u = await db.get(User, eid)
        m = await db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == ws_id, WorkspaceMember.user_id == eid
            )
        )
        return MemberOut(user=UserOut.model_validate(u), role=m.role) if u and m else None
    if entity == "team_member":
        uid = changes.get("member") or changes.get("user_id")
        if not uid:
            return None
        u = await db.get(User, uuid.UUID(str(uid)))
        tm = (
            await db.scalar(select(TeamMember).where(TeamMember.team_id == eid, TeamMember.user_id == u.id))
            if u
            else None
        )
        return {"user": UserOut.model_validate(u), "role": tm.role} if tm else None
    return None


@rpc.method("sync.head")
async def sync_head() -> dict:
    async with SessionLocal() as db:
        return {"sync_id": int(await db.scalar(select(func.max(ActivityLog.id))) or 0)}


@rpc.method("sync.events")
async def sync_events(since: int, limit: int = 500) -> dict:
    async with SessionLocal() as db:
        rows = (await db.scalars(
            select(ActivityLog).where(ActivityLog.id > since).order_by(ActivityLog.id).limit(min(limit, 1000))
        )).all()  # fmt: skip
        out = []
        for r in rows:
            data = (
                None
                if r.action == "deleted"
                else await snapshot(db, r.entity_type, r.entity_id, r.workspace_id, r.changes or {})
            )
            ev = envelope(
                r.id, r.workspace_id, r.actor_user_id, r.entity_type, r.entity_id, r.action, r.changes, data
            )
            ev["at"] = r.created_at.isoformat()
            out.append(ev)
            if r.entity_type == "issue" and (r.changes or {}).get("tasks_added"):
                for t in await db.scalars(select(Task).where(Task.issue_id == r.entity_id)):
                    out.append(
                        envelope(
                            0, r.workspace_id, None, "task", t.id, "upsert", None, TaskOut.model_validate(t)
                        )
                    )
        return {"events": out}


@rpc.method("sync.export")
async def sync_export(
    kind: str, after: str | None = None, limit: int = 500, workspace_id: str | None = None
) -> dict:
    if kind not in EXPORT:
        raise RpcError(-32602, f"unknown kind {kind!r}", {"kinds": sorted(EXPORT)})
    model, ws_col, joins = EXPORT[kind]
    q = select(model, ws_col)
    for m, on in joins:
        q = q.join(m, on)
    if after:
        q = q.where(model.id > uuid.UUID(after))
    if workspace_id:
        q = q.where(ws_col == uuid.UUID(workspace_id))
    q = q.order_by(model.id).limit(min(limit, 1000))
    async with SessionLocal() as db:
        rows = (await db.execute(q)).all()
        objs, wss = [r[0] for r in rows], [r[1] for r in rows]
        evs = await _export(db, kind, objs, wss)
    nxt = str(objs[-1].id) if len(objs) == min(limit, 1000) else None
    return {"events": evs, "next": nxt}


async def _export(db, kind: str, objs: list, wss: list) -> list[dict]:
    if kind in ("issue", "project"):
        outs = await (issue_outs if kind == "issue" else project_outs)(db, objs)
        return [
            envelope(0, ws, None, kind, o.id, "upsert", None, out)
            for o, ws, out in zip(objs, wss, outs, strict=True)
        ]
    if kind in ("member", "team_member"):
        users = {
            u.id: u for u in await db.scalars(select(User).where(User.id.in_([o.user_id for o in objs])))
        }
        evs = []
        for o, ws in zip(objs, wss, strict=True):
            user = UserOut.model_validate(users[o.user_id])
            changes = {"member": str(o.user_id), "role": o.role.value}
            if kind == "member":
                evs.append(
                    envelope(
                        0, ws, None, "member", o.user_id, "upsert", changes, MemberOut(user=user, role=o.role)
                    )
                )
            else:
                evs.append(
                    envelope(
                        0,
                        ws,
                        None,
                        "team_member",
                        o.team_id,
                        "upsert",
                        changes,
                        {"user": user, "role": o.role},
                    )
                )
        return evs
    if kind == "project_member":
        return [envelope(0, ws, None, "project", o.project_id, "upsert", {"member": str(o.user_id), "role": o.role.value}, None)
                for o, ws in zip(objs, wss, strict=True)]  # fmt: skip
    if kind == "team":
        return [
            envelope(0, ws, None, "team", o.id, "upsert", None, team_out(o))
            for o, ws in zip(objs, wss, strict=True)
        ]
    out = PLAIN[kind][1]
    return [
        envelope(0, ws, None, kind, o.id, "upsert", None, out.model_validate(o))
        for o, ws in zip(objs, wss, strict=True)
    ]


@rpc.method("repositories.status")
async def repositories_status(repository_id: str, status: str, status_detail: str | None = None,
                              head_sha: str | None = None, default_branch: str | None = None,
                              indexed_at: str | None = None) -> dict:  # fmt: skip
    async with SessionLocal() as db:
        r = await db.get(Repository, uuid.UUID(repository_id))
        if r is None:
            raise RpcError(-32004, "repository not found")
        changes = {"status": status}
        r.status = RepoStatus(status)
        r.status_detail = status_detail
        if head_sha:
            r.head_sha = changes["head_sha"] = head_sha
        if default_branch and not r.default_branch:
            r.default_branch = default_branch
        if indexed_at:
            r.indexed_at = datetime.fromisoformat(indexed_at)
        await db.flush()
        await db.refresh(r)
        out = RepositoryOut.model_validate(r)
        await events.commit(db, None, ws_id=r.workspace_id, entity="repository", entity_id=r.id, action="updated",
                            changes=changes, data=out)  # fmt: skip
        return {"ok": True}


async def _secret(workspace_id: str, kind: SecretKind) -> str | None:
    async with SessionLocal() as db:
        row = await db.scalar(select(WorkspaceSecret).where(
            WorkspaceSecret.workspace_id == uuid.UUID(workspace_id), WorkspaceSecret.kind == kind))  # fmt: skip
        return secrets.open_(row.ciphertext) if row else None


@rpc.method("secrets.github_token")
async def secrets_github_token(workspace_id: str, full_name: str, access: str = "read") -> dict:
    """→ {token, expires_at} for one repository of the workspace. The private key never leaves work-svc."""
    async with SessionLocal() as db:
        known = await db.scalar(select(Repository.installation_id).where(
            Repository.workspace_id == uuid.UUID(workspace_id), Repository.full_name == full_name))  # fmt: skip
    raw = await _secret(workspace_id, SecretKind.github_app)
    if raw:
        d = json.loads(raw)
        creds = github.AppCreds(str(d["app_id"]), d["private_key"], known or d.get("installation_id"))
    elif creds := github.AppCreds.from_env():
        creds.installation_id = known or creds.installation_id
    else:
        raise RpcError(-32010, "GitHub App is not configured (Organization settings → GitHub App)")
    try:
        return await github.repo_token(creds, full_name, access)
    except github.GitHubError as e:
        raise RpcError(-32011, str(e)) from e


@rpc.method("secrets.openai_key")
async def secrets_openai_key(workspace_id: str) -> dict:
    """oce-svc (R59): the workspace's OpenAI connection and the only models agents may use.
    `api_key` None = not configured (oce-svc falls back to its env in dev)."""
    async with SessionLocal() as db:
        row = await db.scalar(select(WorkspaceSecret).where(
            WorkspaceSecret.workspace_id == uuid.UUID(workspace_id),
            WorkspaceSecret.kind == SecretKind.openai_api_key))  # fmt: skip
    d = openai_models.load(secrets.open_(row.ciphertext)) if row else openai_models.normal({})
    return {"api_key": d.get("api_key"), "base_url": d["base_url"], "models": d["models"],
            "default_model": d["default_model"], "updated_at": row.updated_at.isoformat() if row else None}  # fmt: skip
