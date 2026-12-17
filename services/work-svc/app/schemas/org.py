"""Workspaces, members, teams, projects, milestones, iterations, labels."""

import uuid
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

from ..models import (
    EstimateType,
    IterationRollover,
    ProjectHealth,
    ProjectRole,
    ProjectStatus,
    Role,
    TeamRole,
)
from .session import ORM, UserOut


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,78}$")
    admin_email: str | None = None  # who becomes workspace_admin (default: the caller)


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
    password: str | None = Field(default=None, min_length=8)  # creates a local user if new


class MemberOut(BaseModel):
    user: UserOut
    role: Role


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,9}$")
    description: str | None = None
    color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}$")
    estimate_type: EstimateType = EstimateType.fibonacci
    estimate_allow_zero: bool = False
    estimate_extended: bool = False


class TeamUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    estimate_type: EstimateType | None = None
    estimate_allow_zero: bool | None = None
    estimate_extended: bool | None = None


class TeamOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    key: str
    description: str | None
    color: str
    estimate_type: EstimateType
    estimate_allow_zero: bool
    estimate_extended: bool
    estimate_options: list[int] = []
    my_role: TeamRole | None = None


class TeamMemberIn(BaseModel):
    user_id: uuid.UUID
    role: TeamRole = TeamRole.member


class TeamMemberOut(BaseModel):
    user: UserOut
    role: TeamRole


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}$")
    status: ProjectStatus = ProjectStatus.planned
    priority: int = Field(default=0, ge=0, le=4)
    start_date: date | None = None
    target_date: date | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    status: ProjectStatus | None = None
    health: ProjectHealth | None = None
    priority: int | None = Field(default=None, ge=0, le=4)
    start_date: date | None = None
    target_date: date | None = None


class ProjectMemberIn(BaseModel):
    user_id: uuid.UUID
    role: ProjectRole = ProjectRole.member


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
    slug_id: str  # public id (R79): URLs are /project/<name-slug>-<slug_id>
    name: str
    description: str | None
    color: str
    status: ProjectStatus
    health: ProjectHealth | None
    priority: int
    start_date: date | None
    target_date: date | None
    milestones: list[MilestoneOut] = []
    lead_id: uuid.UUID | None = None
    progress: float = 0.0  # done issues / all (not canceled)


IterationState = Literal["planned", "current", "awaiting_closure", "closed"]


class IterationOut(ORM):
    """A team's planning period (R84). Dates are calendar days (UTC), both inclusive."""

    id: uuid.UUID
    team_id: uuid.UUID
    number: int
    name: str | None
    goal: str | None
    starts_on: date
    ends_on: date
    closed_at: datetime | None
    auto: bool
    issue_count: int = 0
    done_count: int = 0
    state: IterationState = "planned"  # by the team's today (iteration_ops.state_of)


class IterationIn(BaseModel):
    starts_on: date
    ends_on: date
    name: str | None = Field(default=None, max_length=200)
    goal: str | None = Field(default=None, max_length=2000)


class IterationUpdate(BaseModel):
    starts_on: date | None = None
    ends_on: date | None = None
    name: str | None = Field(default=None, max_length=200)
    goal: str | None = Field(default=None, max_length=2000)


class IterationClose(BaseModel):
    """Where the unfinished issues go: "next" iteration, "backlog" (no iteration), or an iteration id of the team."""

    destination: Literal["next", "backlog"] | uuid.UUID


class IterationClosed(BaseModel):
    iteration: IterationOut
    moved: int
    destination: IterationOut | None = None


class IterationSettings(BaseModel):
    """Team cadence (R84). anchor None = not configured: nothing is created automatically."""

    auto: bool = False
    weeks: int = Field(default=2, ge=1, le=8)
    anchor: date | None = None
    ahead: int = Field(default=3, ge=1, le=8)
    rollover: IterationRollover = IterationRollover.review
    timezone: str = Field(default="UTC", max_length=64)  # IANA zone: where the team's days start

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError("unknown time zone") from e
        return v


class PlannedPeriod(BaseModel):
    number: int
    starts_on: date
    ends_on: date
    iteration_id: uuid.UUID | None = None  # an existing planned iteration that gets these dates
    current: bool = False  # contains today: created as the current iteration


class IterationSettingsOut(IterationSettings):
    configured: bool
    periods: list[PlannedPeriod] = []  # the plan these settings give (preview) or gave (after saving)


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
    issue_count: int = 0  # filled by the team settings list


class TeamLabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#6b7280", pattern=r"^#[0-9a-fA-F]{6}$")


class LabelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
