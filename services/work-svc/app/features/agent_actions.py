"""Agents do a member's work (R86): teams, projects, issues and tasks, on the work-svc JSON-RPC door. oce-svc only.

Every write asks Cedar twice on the real resource: with the agent as principal, and with the person who started the
run (`by` in the run token, utils/run_tokens.py). Both must say yes, so nobody gets more through an agent than they
have themselves. Writes then go through the same route functions people use (same checks, activity rows and
realtime events), with the agent as the actor. Reads check the agent only, like `issues.get`. Agents never delete
and never administer (policies/agent.cedar). NON_AGENTIC=TRUE → -32003 for all of them (run_tokens.verify).
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
lazy from doublea_common.jsonrpc import FORBIDDEN, INVALID_PARAMS, RpcError

from .. import events
from ..db import SessionLocal
from ..middleware import authz
from ..middleware.principal import Principal, for_person
from ..models import Project, Task, Team, TeamMember, TeamRole, User, WorkspaceMember
from ..schemas import (
    IssueCreate,
    IssueOut,
    IssueUpdate,
    ProjectCreate,
    ProjectOut,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    TeamCreate,
    UserOut,
)
from ..utils import access, public_ids
from .agent_rpc import _agent
from .rpc import rpc
lazy from . import issues, iterations, labels, projects, tasks, teams

NOT_FOUND, CONFLICT, APP_ERROR = -32004, -32009, -32000
CODES = {403: FORBIDDEN, 404: NOT_FOUND, 409: CONFLICT, 422: INVALID_PARAMS}
ISSUE_FIELDS = {"title", "description", "status", "priority", "estimate", "assignee_id", "label_ids",
                "iteration_id", "milestone_id", "due_date", "project_id"}  # fmt: skip
TASK_FIELDS = {"title", "description", "status", "estimate", "assignee_id"}


@asynccontextmanager
async def _session(token: str, person: bool = True) -> AsyncIterator[tuple[Any, Principal, Principal | None]]:
    """db, the agent, and (for writes) the person who started the run. HTTP errors of the routes → JSON-RPC."""
    async with SessionLocal() as db:
        try:
            ap, c = await _agent(db, token)
            who = await for_person(db, c.by, c.workspace_id) if person and c.by else None
            if person and who is None:
                raise RpcError(FORBIDDEN, "this run acts for nobody who is still a member of the workspace")
            yield db, ap, who
        except HTTPException as e:
            raise RpcError(CODES.get(e.status_code, APP_ERROR), str(e.detail)) from e
        except ValidationError as e:
            msg = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
            raise RpcError(INVALID_PARAMS, msg) from e


async def both(db, ap: Principal, person: Principal, action: str, resource: dict) -> None:
    """R86: Cedar must allow the action for the agent AND for the person who started the run."""
    if not await authz.allowed(db, ap, action, resource):
        raise RpcError(FORBIDDEN, f"Cedar denied '{action}' for the agent")
    if not await authz.allowed(db, person, action, resource):
        raise RpcError(FORBIDDEN, f"Cedar denied '{action}' for the person who started this run")


def _id(value: str | None, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as e:
        raise RpcError(INVALID_PARAMS, f"{what} must be a uuid") from e


def _given(**kw: Any) -> dict:
    return {k: v for k, v in kw.items() if v is not None}


def _fields(changes: Any, allowed: set[str]) -> dict:
    if not isinstance(changes, dict) or not changes:
        raise RpcError(INVALID_PARAMS, "changes must be an object with at least one field")
    if unknown := sorted(set(changes) - allowed):
        raise RpcError(INVALID_PARAMS, f"unknown fields {unknown}; allowed: {sorted(allowed)}")
    return changes


async def _assignee(db, ws: uuid.UUID, user_id: Any) -> None:
    """Only members of this workspace (people or agents) can be assigned."""
    if user_id is not None:
        q = select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == ws, WorkspaceMember.user_id == user_id
        )
        if not await db.scalar(q):
            raise RpcError(INVALID_PARAMS, "the assignee is not a member of this workspace")


def team_out(t: Team) -> dict:
    return {"id": str(t.id), "key": t.key, "name": t.name, "description": t.description}


def project_out(o: ProjectOut) -> dict:
    return o.model_dump(mode="json", include={"id", "slug_id", "team_id", "name", "status", "priority",
                                              "start_date", "target_date", "lead_id"})  # fmt: skip


def issue_out(o: IssueOut) -> dict:
    d = o.model_dump(mode="json", include={"id", "identifier", "title", "status", "priority", "estimate",
                                           "assignee_id", "team_id", "project_id", "iteration_id", "milestone_id",
                                           "due_date"})  # fmt: skip
    return d | {"labels": [{"id": str(lb.id), "name": lb.name} for lb in o.labels]}


def task_out(o: TaskOut) -> dict:
    return o.model_dump(
        mode="json", include={"id", "identifier", "title", "status", "estimate", "assignee_id"}
    )


# ---------- reads (agent only) ----------
@rpc.method("teams.list")
async def agent_teams(run_token: str) -> list[dict]:
    """The workspace's teams; `you_are_member`: where the agent may create projects and work on issues."""
    async with _session(run_token, person=False) as (db, ap, _):
        await authz.check(db, ap, "workspace.read", authz.workspace(ap.workspace_id))
        mine = (await ap.memberships(db)).teams
        q = select(Team).where(Team.workspace_id == ap.workspace_id).order_by(Team.name)
        return [team_out(t) | {"you_are_member": t.id in mine} for t in (await db.execute(q)).scalars()]


@rpc.method("teams.get")
async def agent_team(run_token: str, team_id: str) -> dict:
    """One team and what an issue needs: members (assignees), labels, open iterations, estimates, projects."""
    async with _session(run_token, person=False) as (db, ap, _):
        tid = _id(team_id, "team_id")
        t = await access.team(db, ap, tid)
        members = await teams.list_team_members(tid, p=ap, db=db)  # team.read
        lbls = await labels.list_team_labels(tid, p=ap, db=db)
        its = await iterations.list_iterations(tid, p=ap, db=db)
        prs = (
            await db.execute(select(Project).where(Project.team_id == tid).order_by(Project.name))
        ).scalars()
        return team_out(t) | {
            "estimate_options": access.estimate_options(t),
            "members": [
                {"id": str(m.user.id), "name": m.user.name, "kind": m.user.kind.value, "role": m.role.value}
                for m in members
            ],  # fmt: skip
            "labels": [{"id": str(x.id), "name": x.name} for x in lbls],
            "iterations": [
                {
                    "id": str(x.id),
                    "number": x.number,
                    "name": x.name,
                    "starts_on": str(x.starts_on),
                    "ends_on": str(x.ends_on),
                    "state": x.state,
                }
                for x in its
                if x.closed_at is None
            ],  # fmt: skip
            "projects": [{"id": str(pr.id), "name": pr.name, "status": pr.status.value} for pr in prs],
        }


@rpc.method("projects.list")
async def agent_projects(run_token: str, team_id: str | None = None, query: str | None = None) -> list[dict]:
    async with _session(run_token, person=False) as (db, ap, _):
        q = (
            select(Project, Team)
            .join(Team, Team.id == Project.team_id)
            .where(Team.workspace_id == ap.workspace_id)
        )
        if team_id:
            q = q.where(Project.team_id == _id(team_id, "team_id"))
        if query:
            q = q.where(Project.name.ilike(f"%{query}%"))
        rows = list(await db.execute(q.order_by(Project.name).limit(100)))
        ok = await authz.keep(db, ap, "project.read", rows, lambda r: authz.project(r[0], r[1]))
        return [project_out(o) for o in await projects.outs(db, [pr for pr, _ in ok])]


@rpc.method("tasks.list")
async def agent_tasks(run_token: str, issue_id: str) -> list[dict]:
    async with _session(run_token, person=False) as (db, ap, _):
        return [task_out(o) for o in await tasks.list_tasks(_id(issue_id, "issue_id"), p=ap, db=db)]


# ---------- writes (agent AND person) ----------
@rpc.method("teams.create")
async def agent_team_create(run_token: str, name: str, key: str, description: str | None = None) -> dict:
    """A new team. The person who started the run owns it; the agent joins it as a member (R86)."""
    async with _session(run_token) as (db, ap, person):
        ws = ap.workspace_id
        body = TeamCreate(**_given(name=name, key=str(key).upper(), description=description))
        await both(db, ap, person, "team.create", authz.workspace(ws))
        if await db.scalar(select(Team.id).where(Team.workspace_id == ws, Team.key == body.key)):
            raise RpcError(CONFLICT, f"team key {body.key} already used")
        t = Team(workspace_id=ws, **body.model_dump())
        db.add(t)
        await db.flush()
        roles = [(person.user_id, TeamRole.owner), (ap.user_id, TeamRole.member)]
        db.add_all([TeamMember(team_id=t.id, user_id=u, role=r) for u, r in roles])
        await events.commit(db, ap, ws_id=ws, entity="team", entity_id=t.id, action="created",
                            changes={"owner": str(person.user_id)}, data=teams.team_out(t))  # fmt: skip
        for u, r in roles:
            user = UserOut.model_validate(await db.get(User, u))
            await events.commit(db, ap, ws_id=ws, entity="team_member", entity_id=t.id, action="updated",
                                changes={"member": str(u), "role": r.value}, data={"user": user, "role": r})  # fmt: skip
        return team_out(t) | {"owner_id": str(person.user_id)}


@rpc.method("projects.create")
async def agent_project_create(run_token: str, team_id: str, name: str, description: str | None = None,
                               status: str | None = None, priority: int | None = None,
                               start_date: str | None = None, target_date: str | None = None) -> dict:  # fmt: skip
    async with _session(run_token) as (db, ap, person):
        t = await access.team(db, ap, _id(team_id, "team_id"))
        body = ProjectCreate(**_given(name=name, description=description, status=status, priority=priority,
                                      start_date=start_date, target_date=target_date))  # fmt: skip
        await both(db, ap, person, "project.create", authz.team(t))
        return project_out(await projects.create_project(t.id, body, p=ap, db=db))


@rpc.method("issues.create")
async def agent_issue_create(run_token: str, project_id: str, title: str, description: str | None = None,
                             priority: int | None = None, estimate: int | None = None, assignee_id: str | None = None,
                             iteration_id: str | None = None, milestone_id: str | None = None,
                             due_date: str | None = None, label_ids: list[str] | None = None) -> dict:  # fmt: skip
    """A new issue (it starts in Backlog, R85)."""
    async with _session(run_token) as (db, ap, person):
        pr, t = await access.project(db, ap, _id(project_id, "project_id"))
        body = IssueCreate(**_given(project_id=pr.id, title=title, description=description, priority=priority,
                                    estimate=estimate, assignee_id=assignee_id, iteration_id=iteration_id,
                                    milestone_id=milestone_id, due_date=due_date, label_ids=label_ids))  # fmt: skip
        await both(db, ap, person, "issue.create", authz.project(pr, t))
        await _assignee(db, t.workspace_id, body.assignee_id)
        return issue_out(await issues.create_issue(body, p=ap, db=db))


@rpc.method("issues.update")
async def agent_issue_update(run_token: str, issue_id: str, changes: dict) -> dict:
    """Change an issue. `changes` holds only the fields to change (null clears one). `project_id` moves the issue to
    another project of the same team; both must also be allowed to create issues there."""
    changes = _fields(changes, ISSUE_FIELDS)
    async with _session(run_token) as (db, ap, person):
        i, t = await access.issue(db, ap, _id(issue_id, "issue_id"))
        rest = {k: v for k, v in changes.items() if k != "project_id"}
        body = IssueUpdate.model_validate(rest)
        await both(db, ap, person, "issue.update", authz.issue(i, t))
        await _assignee(db, t.workspace_id, body.assignee_id)
        moved = None
        if changes.get("project_id") and _id(changes["project_id"], "project_id") != i.project_id:
            pr = await db.get(Project, _id(changes["project_id"], "project_id"))
            if pr is None or pr.team_id != t.id:
                raise RpcError(INVALID_PARAMS, "the new project must be in the issue's own team")
            await both(db, ap, person, "issue.create", authz.project(pr, t))
            moved = {"project_id": pr.id, "from_project_id": i.project_id}
            i.project_id = pr.id
            if i.milestone_id and "milestone_id" not in rest:  # a milestone belongs to the old project
                i.milestone_id = None
            await db.flush()
        if rest:
            await issues.update_issue(i.id, body, p=ap, db=db)  # commits the move with it
        out = (await issues.outs(db, [i]))[0]
        if moved:
            await events.commit(db, ap, ws_id=t.workspace_id, entity="issue", entity_id=i.id, action="updated",
                                changes=moved, data=out)  # fmt: skip
        return issue_out(out)


@rpc.method("tasks.create")
async def agent_task_create(run_token: str, issue_id: str, title: str, description: str | None = None,
                            status: str | None = None, estimate: int | None = None,
                            assignee_id: str | None = None) -> dict:  # fmt: skip
    """A task on an issue (ENG-12.3), marked as made by this agent."""
    async with _session(run_token) as (db, ap, person):
        i, t = await access.issue(db, ap, _id(issue_id, "issue_id"))
        body = TaskCreate(**_given(title=title, description=description, status=status, estimate=estimate,
                                   assignee_id=assignee_id))  # fmt: skip
        await both(db, ap, person, "task.write", authz.issue(i, t))
        await _assignee(db, t.workspace_id, body.assignee_id)
        access.check_estimate(t, body.estimate)
        task = Task(issue_id=i.id, **body.model_dump(), source="agent", agent_id=ap.user_id)
        await public_ids.number_tasks(db, i, [task])
        db.add(task)
        await db.flush()
        out = TaskOut.model_validate(task)
        await events.commit(db, ap, ws_id=t.workspace_id, entity="task", entity_id=task.id, action="created",
                            data=out)  # fmt: skip
        return task_out(out)


@rpc.method("tasks.update")
async def agent_task_update(run_token: str, task_id: str, changes: dict) -> dict:
    changes = _fields(changes, TASK_FIELDS)
    async with _session(run_token) as (db, ap, person):
        task, i, t = await access.task(db, ap, _id(task_id, "task_id"))
        body = TaskUpdate.model_validate(changes)
        await both(db, ap, person, "task.write", authz.issue(i, t))
        await _assignee(db, t.workspace_id, body.assignee_id)
        return task_out(await tasks.update_task(task.id, body, p=ap, db=db))
