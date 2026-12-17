"""Login, role picker, current user, app config."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from ..models import ProjectRole, Role, TeamRole, UserKind


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AppConfig(BaseModel):
    non_agentic: bool
    auth_providers: list[str]
    statuses: list[str]
    priorities: dict[int, str]
    estimate_scales: dict[str, list[int]]
    realtime: list[str] = ["sse", "ws"]


class LoginIn(BaseModel):
    provider: str = "local"
    email: str
    password: str


class RoleOption(BaseModel):
    role: Role
    workspace_id: uuid.UUID | None = None
    workspace_name: str | None = None
    label: str


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    role: Role
    workspace_id: uuid.UUID | None


class LoginOut(BaseModel):
    """Either a token (one role) or a role picker (several roles)."""

    needs_role_selection: bool
    selection_token: str | None = None
    roles: list[RoleOption] = []
    token: TokenOut | None = None


class SelectRoleIn(BaseModel):
    selection_token: str
    role: Role
    workspace_id: uuid.UUID | None = None


class UserOut(ORM):
    id: uuid.UUID
    email: str
    name: str
    avatar_url: str | None = None
    is_platform_admin: bool
    is_active: bool
    kind: UserKind = UserKind.human
    agent_key: str | None = None


class TeamRoleOut(BaseModel):
    team_id: uuid.UUID
    role: TeamRole


class ProjectRoleOut(BaseModel):
    project_id: uuid.UUID
    role: ProjectRole


class MeOut(BaseModel):
    user: UserOut
    role: Role
    workspace_id: uuid.UUID | None
    permissions: list[str]  # Cedar-allowed actions on the active workspace / platform
    teams: list[TeamRoleOut] = []
    projects: list[ProjectRoleOut] = []
    available_roles: list[RoleOption]


class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8)
    is_platform_admin: bool = False
