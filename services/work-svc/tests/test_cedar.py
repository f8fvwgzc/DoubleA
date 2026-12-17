"""Cedar policy tests (R22-R24). Pure engine checks: no database, no server.

Each case builds the same entities the routes build (app/middleware/authz.py) and asks Cedar.
"""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.middleware import authz, cedar
from app.middleware.principal import Memberships, Principal
from app.models import Role, UserKind, Visibility

WS, OTHER_WS = uuid.uuid4(), uuid.uuid4()
ENG = NS(id=uuid.uuid4(), workspace_id=WS)
DES = NS(id=uuid.uuid4(), workspace_id=WS)
WEB = NS(id=uuid.uuid4(), team_id=ENG.id)
API = NS(id=uuid.uuid4(), team_id=ENG.id)
ENG_ISSUE = NS(id=uuid.uuid4(), project_id=WEB.id)
DES_ISSUE = NS(id=uuid.uuid4(), project_id=None)


def principal(role: Role, ws=WS, kind=UserKind.human, **m) -> Principal:
    p = Principal(uuid.uuid4(), "x@y", "X", role == Role.platform_admin, role, ws, "jti", 0, kind=kind)
    p._m = Memberships(**{k: set(v) for k, v in m.items()})
    return p


def ask(p: Principal, action: str, resource: dict, agentic: bool = True) -> bool:
    entity = asyncio.run(authz.principal_entity(None, p))  # memberships preset, no db needed
    ctx = authz.context(p) | {"agentic": agentic}
    return cedar.decide(entity, [(action, resource)], ctx)[0]


def artifact(visibility: Visibility, project=WEB) -> dict:
    a = NS(id=uuid.uuid4(), team_id=ENG.id, workspace_id=WS, project_id=project.id, visibility=visibility)
    return authz.artifact(a)


ADMIN = principal(Role.workspace_admin)
CONSOLE = principal(Role.platform_admin, ws=None)
MINA = principal(Role.member, teams={ENG.id}, projects={WEB.id}, led_projects={WEB.id})
TOMA = principal(Role.member, teams={ENG.id}, owned_teams={ENG.id}, projects={API.id}, led_projects={API.id})
DESIGNER = principal(Role.member, teams={DES.id})
GUEST = principal(Role.guest, teams={ENG.id})
CODER = principal(Role.member, kind=UserKind.agent, teams={ENG.id}, projects={WEB.id})
PLANNER = principal(Role.member, kind=UserKind.agent, teams={ENG.id})
AGENT_GUEST = principal(Role.guest, kind=UserKind.agent, teams={ENG.id})
OWNER_AGENT = principal(Role.member, kind=UserKind.agent, teams={ENG.id}, owned_teams={ENG.id})

W, OW, PLATFORM = authz.workspace(WS), authz.workspace(OTHER_WS), authz.platform()
T_ENG, T_DES = authz.team(ENG), authz.team(DES)
P_WEB, P_API = authz.project(WEB, ENG), authz.project(API, ENG)
I_ENG, I_DES = authz.issue(ENG_ISSUE, ENG), authz.issue(DES_ISSUE, DES)

CASES = [
    # platform_admin: console only
    (CONSOLE, "workspace.create", PLATFORM, True),
    (CONSOLE, "workspace.read", W, False),
    # workspace_admin: everything in its workspace, nothing outside, no console
    (ADMIN, "member.manage", W, True),
    (ADMIN, "issue.delete", I_DES, True),
    (ADMIN, "workspace.read", OW, False),
    (ADMIN, "platform.manage", PLATFORM, False),
    (ADMIN, "artifact.read", artifact(Visibility.project), True),
    (ADMIN, "settings.manage", W, True),
    (ADMIN, "repository.manage", W, True),
    (ADMIN, "settings.manage", OW, False),
    # member: creates teams; works only in own teams
    (MINA, "team.create", W, True),
    (MINA, "member.manage", W, False),
    (MINA, "settings.manage", W, False),
    (MINA, "repository.manage", W, False),
    (MINA, "repository.read", W, True),
    (MINA, "issue.update", I_ENG, True),
    (MINA, "issue.update", I_DES, False),
    (MINA, "issue.read", I_DES, True),
    # member: creates projects in any team of the workspace (R81), not in another workspace
    (MINA, "project.create", T_ENG, True),
    (DESIGNER, "project.create", T_ENG, True),
    (DESIGNER, "project.create", authz.team(NS(id=uuid.uuid4(), workspace_id=OTHER_WS)), False),
    (GUEST, "project.create", T_ENG, False),
    # project_lead: own project only
    (MINA, "project.update", P_WEB, True),
    (MINA, "project.update", P_API, False),
    # team_owner: invites, creates projects, assigns leads in own team
    (TOMA, "team.invite", T_ENG, True),
    (TOMA, "project.assign_lead", P_WEB, True),
    (TOMA, "team.invite", T_DES, False),
    # guest: read and comment only
    (GUEST, "issue.read", I_ENG, True),
    (GUEST, "comment.create", I_ENG, True),
    (GUEST, "issue.update", I_ENG, False),
    (GUEST, "team.create", W, False),
    (GUEST, "artifact.read", artifact(Visibility.team), False),
    # artifacts: never public
    (DESIGNER, "artifact.read", artifact(Visibility.team), False),
    (TOMA, "artifact.read", artifact(Visibility.team), True),
    (MINA, "artifact.read", artifact(Visibility.project), True),
    (principal(Role.member, teams={ENG.id}), "artifact.read", artifact(Visibility.project), False),
    # agents: members, never admins; tools from agent.cedar
    (CODER, "issue.update", I_ENG, True),
    (CODER, "comment.create", I_ENG, True),
    (CODER, "artifact.create", I_ENG, True),
    (CODER, "member.manage", W, False),
    (CODER, "tool.fs_read", W, True),
    (CODER, "tool.context_read", W, True),
    (CODER, "tool.context_read", OW, False),
    (CODER, "settings.manage", W, False),
    (CODER, "repository.manage", W, False),
    (CODER, "tool.fs_write", P_WEB, True),
    (CODER, "tool.fs_write", P_API, False),
    (CODER, "tool.exec", P_WEB, True),  # sandboxed code runs in its own project (R54)
    (CODER, "tool.exec", P_API, False),
    (PLANNER, "tool.exec", P_WEB, False),
    (CODER, "agent.create", T_ENG, False),
    # agent.create (R46): admins any team, team owners their own team only
    (ADMIN, "agent.create", T_DES, True),
    (TOMA, "agent.create", T_ENG, True),
    (TOMA, "agent.create", T_DES, False),
    (MINA, "agent.create", T_ENG, False),
    (GUEST, "agent.create", T_ENG, False),
    (ADMIN, "agent.manage", W, True),
    (ADMIN, "agent.manage", OW, False),
    (PLANNER, "tool.fs_write", P_WEB, False),
    (PLANNER, "artifact.create", I_DES, False),
    # agents do a member's work (R86): teams, projects in their own teams, issues and tasks; no admin, no labels/views
    (CODER, "team.create", W, True),
    (CODER, "team.create", OW, False),
    (AGENT_GUEST, "team.create", W, False),
    (CODER, "project.create", T_ENG, True),
    (CODER, "project.create", T_DES, False),  # members may (R81); agents only in their own teams
    (DESIGNER, "project.create", T_ENG, True),
    (CODER, "issue.create", P_API, True),
    (CODER, "task.write", I_ENG, True),
    (CODER, "issue.update", I_DES, False),
    (CODER, "issue.delete", I_ENG, True),  # Cedar allows it; agents get no delete tool (R86)
    (CODER, "label.create", W, False),
    (CODER, "view.create", W, False),
    (CODER, "team.update", T_ENG, False),
    (CODER, "team.invite", T_ENG, False),
    (CODER, "project.update", P_WEB, False),
    (CODER, "project.assign_lead", P_WEB, False),
    (CODER, "milestone.write", P_WEB, False),
    (OWNER_AGENT, "team.update", T_ENG, False),  # even as a team owner, an agent never administers
    (OWNER_AGENT, "project.create", T_ENG, True),
    # humans never get tools, even admins
    (ADMIN, "tool.fs_read", W, False),
]


@pytest.mark.parametrize("p,action,resource,expected", CASES)
def test_policy(p, action, resource, expected):
    assert ask(p, action, resource) is expected


def test_non_agentic_turns_off_agents_and_agentic_actions():
    assert ask(CODER, "issue.read", I_ENG, agentic=False) is False
    assert ask(ADMIN, "artifact.read", artifact(Visibility.team), agentic=False) is False
    assert ask(MINA, "agent.use", W, agentic=False) is False
    assert ask(ADMIN, "agent.manage", W, agentic=False) is False
    assert ask(MINA, "issue.update", I_ENG, agentic=False) is True


def test_policies_validate():
    assert cedar.validate() == []


def test_rules_count_work_actions_somewhere_in_scope(monkeypatch):
    """authz.rules (R86): project.create / issue.create / issue.update / task.write count when one team, project
    or issue of the scope allows them; probe issues stand for "any issue of this project"."""
    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    checks = authz.work_checks([ENG, DES], [(WEB, ENG)])

    def allowed(p):
        ok = cedar.decide(asyncio.run(authz.principal_entity(None, p)), checks, authz.context(p))
        return {a for (a, _), y in zip(checks, ok, strict=True) if y}

    assert allowed(CODER) == {"project.create", "issue.create", "issue.update", "task.write"}
    assert allowed(principal(Role.member, kind=UserKind.agent, teams={DES.id})) == {"project.create"}
    assert allowed(AGENT_GUEST) == set()


def test_rules_report_work_actions(monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")

    async def scope(_db, _p):
        return [ENG], [(WEB, ENG)]

    monkeypatch.setattr(authz, "_work_scope", scope)
    got = asyncio.run(authz.rules(None, CODER))
    assert {"team.create", "project.create", "issue.create", "issue.update", "task.write"} <= set(
        got["actions"]
    )
    assert "label.create" not in got["actions"]
    in_project = asyncio.run(authz.rules(None, CODER, (WEB, ENG)))
    assert {"issue.create", "issue.update", "task.write", "project.create"} <= set(in_project["actions"])
