"""The caller of a request, as the token middleware found it, plus lazily loaded memberships."""

import uuid
from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    Project,
    ProjectMember,
    ProjectRole,
    Role,
    Team,
    TeamMember,
    TeamRole,
    User,
    UserKind,
    WorkspaceMember,
)
from ..utils.errors import unauthorized


@dataclass
class Memberships:
    teams: set[uuid.UUID] = field(default_factory=set)
    owned_teams: set[uuid.UUID] = field(default_factory=set)
    projects: set[uuid.UUID] = field(default_factory=set)
    led_projects: set[uuid.UUID] = field(default_factory=set)


@dataclass
class Principal:
    user_id: uuid.UUID
    email: str
    name: str
    is_platform_admin: bool
    role: Role
    workspace_id: uuid.UUID | None
    jti: str
    exp: int
    kind: UserKind = UserKind.human
    cedar: dict | None = field(default=None, repr=False)  # Cedar principal entity, built once per request
    _m: Memberships | None = None

    @property
    def is_admin_console(self) -> bool:
        return self.role == Role.platform_admin

    async def memberships(self, db: AsyncSession) -> Memberships:
        """Team and project roles inside the active workspace (loaded once per request)."""
        if self._m is not None:
            return self._m
        m = Memberships()
        if self.workspace_id:
            teams = await db.execute(
                select(TeamMember.team_id, TeamMember.role)
                .join(Team, Team.id == TeamMember.team_id)
                .where(TeamMember.user_id == self.user_id, Team.workspace_id == self.workspace_id)
            )
            for team_id, role in teams:
                m.teams.add(team_id)
                if role == TeamRole.owner:
                    m.owned_teams.add(team_id)
            projects = await db.execute(
                select(ProjectMember.project_id, ProjectMember.role)
                .join(Project, Project.id == ProjectMember.project_id)
                .join(Team, Team.id == Project.team_id)
                .where(ProjectMember.user_id == self.user_id, Team.workspace_id == self.workspace_id)
            )
            for project_id, role in projects:
                m.projects.add(project_id)
                if role == ProjectRole.lead:
                    m.led_projects.add(project_id)
        self._m = m
        return m


async def for_agent(db: AsyncSession, agent: User, ws_id: uuid.UUID) -> Principal | None:
    """An agent acting in a workspace (oce-svc callbacks). None if it is not a member there."""
    role = await db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == ws_id, WorkspaceMember.user_id == agent.id
        )
    )
    if agent.kind != UserKind.agent or not agent.is_active or role is None:
        return None
    return Principal(
        user_id=agent.id, email=agent.email, name=agent.name, is_platform_admin=False,
        role=role, workspace_id=ws_id, jti="", exp=0, kind=UserKind.agent,
    )  # fmt: skip


async def for_person(db: AsyncSession, user_id: uuid.UUID, ws_id: uuid.UUID) -> Principal | None:
    """The person who started an agent run, with their workspace role now (R86). None if they left or are
    disabled, so an agent acting for them is refused too."""
    row = (
        await db.execute(
            select(User, WorkspaceMember.role)
            .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
            .where(WorkspaceMember.workspace_id == ws_id, User.id == user_id)
        )
    ).first()
    if row is None or not row[0].is_active or row[0].kind != UserKind.human:
        return None
    u, role = row
    return Principal(
        user_id=u.id, email=u.email, name=u.name, is_platform_admin=u.is_platform_admin,
        role=role, workspace_id=ws_id, jti="", exp=0, kind=UserKind.human,
    )  # fmt: skip


def current(request: Request) -> Principal:
    """FastAPI dependency. The token middleware already validated the token."""
    p = getattr(request.state, "principal", None)
    if p is None:
        raise unauthorized()
    return p
