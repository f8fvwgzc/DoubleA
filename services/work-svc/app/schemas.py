from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from .models import EstimateType, ProjectHealth, ProjectStatus, Role, Status


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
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
    """Either a token (one role) or a role picker (many roles)."""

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
    is_platform_admin: bool
    is_active: bool


class MeOut(BaseModel):
    user: UserOut
    role: Role
    workspace_id: uuid.UUID | None
    permissions: list[str]
    available_roles: list[RoleOption]


class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8)
    is_platform_admin: bool = False


# ---------- config ----------
class AppConfig(BaseModel):
    non_agentic: bool
    auth_providers: list[str]
    statuses: list[str]
    priorities: dict[int, str]
    estimate_scales: dict[str, list[int]]


# ---------- workspace ----------
class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,78}$")
    owner_email: str | None = None  # platform admin may create for someone else


class WorkspaceOut(ORM):
    id: uuid.UUID
    name: str
    slug: str
    owner_id: uuid.UUID
    created_at: datetime


class MemberIn(BaseModel):
    email: str
    role: Role = Role.member
    name: str | None = None
    password: str | None = Field(default=None, min_length=8)  # create local user if new


class MemberOut(BaseModel):
    user: UserOut
    role: Role


# ---------- team ----------
class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    description: str | None = None
    estimate_type: EstimateType = EstimateType.fibonacci
    estimate_allow_zero: bool = False
    estimate_extended: bool = False


class TeamUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    estimate_type: EstimateType | None = None
    estimate_allow_zero: bool | None = None
    estimate_extended: bool | None = None


class TeamOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    key: str
    description: str | None
    estimate_type: EstimateType
    estimate_allow_zero: bool
    estimate_extended: bool
    estimate_options: list[int] = []


# ---------- project / milestone ----------
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    status: ProjectStatus = ProjectStatus.planned
    priority: int = Field(default=0, ge=0, le=4)
    lead_id: uuid.UUID | None = None
    start_date: date | None = None
    target_date: date | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    status: ProjectStatus | None = None
    health: ProjectHealth | None = None
    priority: int | None = Field(default=None, ge=0, le=4)
    lead_id: uuid.UUID | None = None
    start_date: date | None = None
    target_date: date | None = None


class MilestoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    target_date: date | None = None
    sort_order: float = 0


class MilestoneOut(ORM):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str | None
    target_date: date | None
    sort_order: float


class ProjectOut(ORM):
    id: uuid.UUID
    team_id: uuid.UUID
    name: str
    description: str | None
    status: ProjectStatus
    health: ProjectHealth | None
    priority: int
    lead_id: uuid.UUID | None
    start_date: date | None
    target_date: date | None
    milestones: list[MilestoneOut] = []
    progress: float = 0.0  # done issues / all (not canceled)


# ---------- labels ----------
class LabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#6b7280", pattern=r"^#[0-9a-fA-F]{6}$")
    team_id: uuid.UUID | None = None


class LabelOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: uuid.UUID | None
    name: str
    color: str


# ---------- issue ----------
class IssueCreate(BaseModel):
    project_id: uuid.UUID
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    status: Status = Status.backlog
    priority: int = Field(default=0, ge=0, le=4)
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    due_date: date | None = None
    label_ids: list[uuid.UUID] = []


class IssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    status: Status | None = None
    priority: int | None = Field(default=None, ge=0, le=4)
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    due_date: date | None = None
    label_ids: list[uuid.UUID] | None = None


class IssueOut(ORM):
    id: uuid.UUID
    team_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID | None
    number: int
    identifier: str
    title: str
    description: str | None
    status: Status
    priority: int
    estimate: int | None
    assignee_id: uuid.UUID | None
    creator_id: uuid.UUID
    due_date: date | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    labels: list[LabelOut] = []
    task_count: int = 0
    task_done: int = 0


class IssueFilter(BaseModel):
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    status: list[Status] = []
    priority: list[int] = []
    assignee_ids: list[uuid.UUID] = []
    label_ids: list[uuid.UUID] = []
    q: str | None = None


# ---------- task ----------
class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    status: Status = Status.backlog
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    sort_order: float = 0


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    status: Status | None = None
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    sort_order: float | None = None


class TaskOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    title: str
    description: str | None
    status: Status
    estimate: int | None
    assignee_id: uuid.UUID | None
    sort_order: float
    source: str
    agent_key: str | None
    created_at: datetime


class TaskProposal(BaseModel):
    title: str
    description: str | None = None
    estimate: int | None = None


class AcceptProposalsIn(BaseModel):
    agent_key: str | None = None
    tasks: list[TaskProposal]


# ---------- comments / attachments ----------
class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class CommentOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    author_id: uuid.UUID | None
    agent_key: str | None
    body: str
    created_at: datetime


class AttachmentOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    filename: str
    content_type: str
    size: int
    created_at: datetime


# ---------- views ----------
class ViewIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    filters: IssueFilter = IssueFilter()
    layout: Literal["list", "board"] = "list"
    group_by: Literal["status", "priority", "assignee", "project", "milestone", "none"] = "status"
    order_by: Literal["priority", "updated", "created", "estimate", "due_date"] = "priority"
    shared: bool = False


class ViewOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    description: str | None
    team_id: uuid.UUID | None
    project_id: uuid.UUID | None
    filters: dict
    layout: str
    group_by: str
    order_by: str
    shared: bool


# ---------- agentic ----------
class ChatIn(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=80)
    message: str = Field(min_length=1, max_length=20000)
    agent_key: str = "assistant"
    issue_id: uuid.UUID | None = None  # optional context


class ProposeOut(BaseModel):
    agent_key: str
    tasks: list[TaskProposal]
