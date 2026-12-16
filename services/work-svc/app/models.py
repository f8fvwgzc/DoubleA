"""Work model: Workspace > Team > Project > Issue > Task (1 issue - many tasks, no sub-issues).

Linear-like extras: estimates per team, project milestones, labels, comments, saved views.
"""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

SCHEMA = "work"


def new_id() -> uuid.UUID:
    return uuid.uuid7()


def fk(target: str, **kw) -> ForeignKey:
    return ForeignKey(f"{SCHEMA}.{target}", **kw)


class Role(str, enum.Enum):
    platform_admin = "platform_admin"
    workspace_owner = "workspace_owner"
    workspace_admin = "workspace_admin"
    member = "member"
    guest = "guest"


class Status(str, enum.Enum):
    """Fixed workflow. Same for every team (unlike Linear's custom states)."""

    backlog = "Backlog"
    ready = "Ready"
    in_progress = "InProgress"
    waiting = "Waiting"
    done = "Done"
    canceled = "Canceled"


class Priority(int, enum.Enum):
    """Linear priorities: 0 none, 1 urgent, 2 high, 3 medium, 4 low."""

    none = 0
    urgent = 1
    high = 2
    medium = 3
    low = 4


class EstimateType(str, enum.Enum):
    """Linear estimate scales."""

    not_used = "not_used"
    exponential = "exponential"  # 1 2 4 8 16 (+32 64 extended)
    fibonacci = "fibonacci"  # 1 2 3 5 8 (+13 21 extended)
    linear = "linear"  # 1 2 3 4 5 (+6 7 extended)
    tshirt = "tshirt"  # XS S M L XL (+XXL XXXL extended) stored as 1 2 3 5 8 13 21


ESTIMATE_SCALES: dict[EstimateType, list[int]] = {
    EstimateType.exponential: [1, 2, 4, 8, 16, 32, 64],
    EstimateType.fibonacci: [1, 2, 3, 5, 8, 13, 21],
    EstimateType.linear: [1, 2, 3, 4, 5, 6, 7],
    EstimateType.tshirt: [1, 2, 3, 5, 8, 13, 21],
}
TSHIRT_LABELS = {1: "XS", 2: "S", 3: "M", 5: "L", 8: "XL", 13: "XXL", 21: "XXXL"}


class ProjectStatus(str, enum.Enum):
    backlog = "backlog"
    planned = "planned"
    in_progress = "in_progress"
    paused = "paused"
    completed = "completed"
    canceled = "canceled"


class ProjectHealth(str, enum.Enum):
    on_track = "on_track"
    at_risk = "at_risk"
    off_track = "off_track"


def _enum(e: type[enum.Enum], name: str) -> Enum:
    return Enum(e, name=name, schema=SCHEMA, values_callable=lambda x: [m.value for m in x])


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class User(Base, Timestamped):
    __tablename__ = "users"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(300))
    auth_provider: Mapped[str] = mapped_column(String(40), default="local")
    external_id: Mapped[str | None] = mapped_column(String(300))  # e.g. Entra object id later
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Workspace(Base, Timestamped):
    __tablename__ = "workspaces"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(fk("users.id"))


class WorkspaceMember(Base, Timestamped):
    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[Role] = mapped_column(_enum(Role, "role"))


class Team(Base, Timestamped):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("workspace_id", "key"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    key: Mapped[str] = mapped_column(String(10))  # issue prefix, e.g. ENG -> ENG-12
    description: Mapped[str | None] = mapped_column(Text)
    estimate_type: Mapped[EstimateType] = mapped_column(_enum(EstimateType, "estimate_type"), default=EstimateType.fibonacci)
    estimate_allow_zero: Mapped[bool] = mapped_column(Boolean, default=False)
    estimate_extended: Mapped[bool] = mapped_column(Boolean, default=False)
    issue_seq: Mapped[int] = mapped_column(Integer, default=0)


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    is_lead: Mapped[bool] = mapped_column(Boolean, default=False)


class Project(Base, Timestamped):
    __tablename__ = "projects"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProjectStatus] = mapped_column(_enum(ProjectStatus, "project_status"), default=ProjectStatus.planned)
    health: Mapped[ProjectHealth | None] = mapped_column(_enum(ProjectHealth, "project_health"))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    start_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    milestones: Mapped[list[Milestone]] = relationship(back_populates="project", order_by="Milestone.sort_order", lazy="selectin")


class Milestone(Base, Timestamped):
    __tablename__ = "milestones"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    target_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[float] = mapped_column(default=0)
    project: Mapped[Project] = relationship(back_populates="milestones")


issue_labels = Table(
    "issue_labels",
    Base.metadata,
    Column("issue_id", fk("issues.id", ondelete="CASCADE"), primary_key=True),
    Column("label_id", fk("labels.id", ondelete="CASCADE"), primary_key=True),
    schema=SCHEMA,
)


class Label(Base, Timestamped):
    __tablename__ = "labels"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[uuid.UUID | None] = mapped_column(fk("teams.id", ondelete="CASCADE"))  # None = workspace label
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(16), default="#6b7280")


class Issue(Base, Timestamped):
    __tablename__ = "issues"
    __table_args__ = (UniqueConstraint("team_id", "number"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(fk("milestones.id", ondelete="SET NULL"))
    number: Mapped[int] = mapped_column(Integer)
    identifier: Mapped[str] = mapped_column(String(24), index=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(_enum(Status, "status"), default=Status.backlog, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    estimate: Mapped[int | None] = mapped_column(Integer)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"), index=True)
    creator_id: Mapped[uuid.UUID] = mapped_column(fk("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[float] = mapped_column(default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    labels: Mapped[list[Label]] = relationship(secondary=issue_labels, lazy="selectin")


class Task(Base, Timestamped):
    __tablename__ = "tasks"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(_enum(Status, "status"), default=Status.backlog)
    estimate: Mapped[int | None] = mapped_column(Integer)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    sort_order: Mapped[float] = mapped_column(default=0)
    source: Mapped[str] = mapped_column(String(20), default="human")  # human | agent
    agent_key: Mapped[str | None] = mapped_column(String(80))


class Comment(Base, Timestamped):
    __tablename__ = "comments"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    agent_key: Mapped[str | None] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)


class Attachment(Base, Timestamped):
    __tablename__ = "attachments"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    uploader_id: Mapped[uuid.UUID] = mapped_column(fk("users.id"))
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(Integer)
    object_key: Mapped[str] = mapped_column(String(400))


class View(Base, Timestamped):
    """Saved, filtered list of issues (Linear custom views)."""

    __tablename__ = "views"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    team_id: Mapped[uuid.UUID | None] = mapped_column(fk("teams.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(fk("projects.id", ondelete="CASCADE"))
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    layout: Mapped[str] = mapped_column(String(20), default="list")  # list | board
    group_by: Mapped[str] = mapped_column(String(30), default="status")
    order_by: Mapped[str] = mapped_column(String(30), default="priority")
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
