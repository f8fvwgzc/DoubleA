"""Cedar PARC requests (R22). This file decides nothing: it maps rows to Cedar entities and asks.

P  User entity: parents = the Role entities it holds + active workspace + its teams and projects
A  DoubleA::Action::"<name>" (groups in policies/schema.cedarschema)
R  Platform | Workspace | Team | Project | Issue | Artifact, parents = the whole chain
C  {workspace: the token's workspace, agentic: NON_AGENTIC is off}

Routes call `await authz.check(db, p, "issue.update", authz.issue(i, t))`.
"""

import uuid
from collections.abc import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models import Artifact, Issue, Project, Team, UserKind
from ..utils.errors import forbidden
from . import cedar
from .principal import Memberships, Principal

PLATFORM_ID = "doublea"
PLATFORM_ACTIONS = ["platform.manage", "workspace.create", "workspace.list"]
WORKSPACE_ACTIONS = [
    "workspace.read", "workspace.update", "member.manage", "team.create", "label.create", "view.create",
    "agent.use", "agent.manage", "settings.manage", "repository.read", "repository.manage",
]  # fmt: skip
PROJECT_ACTIONS = ["project.read", "project.update", "milestone.write", "issue.create"]
TOOL_ACTIONS = [
    "tool.fs_read", "tool.web_search", "tool.web_fetch", "tool.context_read",
    "tool.fs_write", "tool.fs_move", "tool.fs_delete", "tool.apply_patch",
    "tool.exec", "tool.shell", "tool.spawn",
]  # fmt: skip


# ---------- R: resources ----------
def platform() -> cedar.Entity:
    return cedar.entity("Platform", PLATFORM_ID)


def workspace(ws_id: uuid.UUID) -> cedar.Entity:
    return cedar.entity("Workspace", ws_id)


def team(t: Team) -> cedar.Entity:
    return cedar.entity("Team", t.id, parents=[cedar.uid("Workspace", t.workspace_id)])


def project(pr: Project, t: Team) -> cedar.Entity:
    chain = [cedar.uid("Team", t.id), cedar.uid("Workspace", t.workspace_id)]
    return cedar.entity("Project", pr.id, {"team": cedar.ref("Team", t.id)}, chain)


def _scoped(kind: str, id: uuid.UUID, team_id, ws_id, project_id, **attrs) -> cedar.Entity:
    attrs["team"] = cedar.ref("Team", team_id)
    chain = [cedar.uid("Team", team_id), cedar.uid("Workspace", ws_id)]
    if project_id:
        attrs["project"] = cedar.ref("Project", project_id)
        chain.insert(0, cedar.uid("Project", project_id))
    return cedar.entity(kind, id, attrs, chain)


def issue(i: Issue, t: Team) -> cedar.Entity:
    return _scoped("Issue", i.id, t.id, t.workspace_id, i.project_id)


def artifact(a: Artifact) -> cedar.Entity:
    return _scoped("Artifact", a.id, a.team_id, a.workspace_id, a.project_id, visibility=a.visibility.value)


# ---------- P and C ----------
def _roles(p: Principal, m: Memberships) -> list[str]:
    """The Role entities the user is `in` for this request (data, not a decision)."""
    held = [p.role.value]
    held += ["agent"] if p.kind == UserKind.agent else []
    held += ["team_owner"] if m.owned_teams else []
    held += ["project_lead"] if m.led_projects else []
    return held


async def principal_entity(db: AsyncSession, p: Principal) -> cedar.Entity:
    if p.cedar is None:
        m = await p.memberships(db)
        parents = [cedar.uid("Role", r) for r in _roles(p, m)]
        parents += [cedar.uid("Workspace", p.workspace_id)] if p.workspace_id else []
        parents += [cedar.uid("Team", x) for x in m.teams] + [cedar.uid("Project", x) for x in m.projects]
        attrs = {
            "owner_of": [cedar.ref("Team", x) for x in m.owned_teams],
            "lead_of": [cedar.ref("Project", x) for x in m.led_projects],
        }
        p.cedar = cedar.entity("User", p.user_id, attrs, parents)
    return p.cedar


def context(p: Principal) -> dict:
    ctx: dict = {"agentic": not settings().non_agentic}
    if p.workspace_id:
        ctx["workspace"] = cedar.ref("Workspace", p.workspace_id)
    return ctx


# ---------- asking ----------
async def decide(db: AsyncSession, p: Principal, checks: list[tuple[str, cedar.Entity]]) -> list[bool]:
    return cedar.decide(await principal_entity(db, p), checks, context(p))


async def allowed(db: AsyncSession, p: Principal, action: str, resource: cedar.Entity) -> bool:
    return (await decide(db, p, [(action, resource)]))[0]


async def check(db: AsyncSession, p: Principal, action: str, resource: cedar.Entity) -> None:
    if not await allowed(db, p, action, resource):
        raise forbidden(f"Cedar denied '{action}'")


async def allowed_actions(
    db: AsyncSession, p: Principal, actions: list[str], resource: cedar.Entity
) -> list[str]:
    ok = await decide(db, p, [(a, resource) for a in actions])
    return [a for a, y in zip(actions, ok, strict=True) if y]


async def keep[T](
    db: AsyncSession, p: Principal, action: str, rows: Iterable[T], to_entity: Callable[[T], cedar.Entity]
) -> list[T]:
    """Filter a list with one batch call (e.g. which artifacts this caller may read)."""
    rows = list(rows)
    ok = await decide(db, p, [(action, to_entity(r)) for r in rows])
    return [r for r, y in zip(rows, ok, strict=True) if y]


async def permissions(db: AsyncSession, p: Principal) -> list[str]:
    """What the UI may show: allowed actions on the platform and on the active workspace."""
    checks = [(a, platform()) for a in PLATFORM_ACTIONS]
    if p.workspace_id:
        checks += [(a, workspace(p.workspace_id)) for a in WORKSPACE_ACTIONS]
    ok = await decide(db, p, checks)
    return [a for (a, _), y in zip(checks, ok, strict=True) if y]


def probe_issue(pr: Project, t: Team) -> cedar.Entity:
    """Any issue of this project, as Cedar sees it: policies look only at its team and project."""
    return _scoped("Issue", f"any-issue-of-{pr.id}", t.id, t.workspace_id, pr.id)


def work_checks(teams: list[Team], projects: list[tuple[Project, Team]]) -> list[tuple[str, cedar.Entity]]:
    """WORK_ACTIONS on each team / project / issue of a run's scope: an action counts when one of them allows it."""
    checks = [("project.create", team(t)) for t in teams]
    for pr, t in projects:
        checks += [("issue.create", project(pr, t)), ("issue.update", probe_issue(pr, t)),
                   ("task.write", probe_issue(pr, t))]  # fmt: skip
    return checks


async def _work_scope(db: AsyncSession, p: Principal) -> tuple[list[Team], list[tuple[Project, Team]]]:
    """The agent's teams and their projects: where an agent may work at all (team-member-work)."""
    ids = (await p.memberships(db)).teams
    if not ids:
        return [], []
    teams = {t.id: t for t in (await db.execute(select(Team).where(Team.id.in_(ids)))).scalars()}
    prs = (await db.execute(select(Project).where(Project.team_id.in_(ids)).limit(500))).scalars()
    return list(teams.values()), [(pr, teams[pr.team_id]) for pr in prs]


WORK_ACTIONS = ["project.create", "issue.create", "issue.update", "task.write"]  # agent platform writes (R86)


async def rules(db: AsyncSession, p: Principal, scope: tuple[Project, Team] | None = None) -> dict:
    """An agent's rules (R24): which tools and actions Cedar allows, in a workspace or one project. WORK_ACTIONS
    count when Cedar allows them on at least one team, project or issue of the scope (R86); work-svc still checks
    each call on its real resource, for the agent and the person who started the run."""
    resource = project(*scope) if scope else workspace(p.workspace_id)
    actions = TOOL_ACTIONS + (PROJECT_ACTIONS if scope else WORKSPACE_ACTIONS)
    teams, projects = ([scope[1]], [scope]) if scope else await _work_scope(db, p)
    checks = [(a, resource) for a in actions] + work_checks(teams, projects)
    ok = await decide(db, p, checks)
    allow = {a for (a, _), y in zip(checks, ok, strict=True) if y}
    tools = [a.removeprefix("tool.") for a in TOOL_ACTIONS]
    names = actions + [a for a in WORK_ACTIONS if a not in actions]
    return {
        "principal": str(p.user_id),
        "scope": resource["uid"],
        "tools_allow": [t for t in tools if f"tool.{t}" in allow],
        "tools_deny": [t for t in tools if f"tool.{t}" not in allow],
        "actions": [a for a in names if a in allow and not a.startswith("tool.")],
    }
