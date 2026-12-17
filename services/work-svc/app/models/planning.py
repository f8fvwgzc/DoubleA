"""Planning: projects, project members, milestones, iterations (tables 6-8 + project_members)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base
from .base import (
    SCHEMA,
    ProjectHealth,
    ProjectRole,
    ProjectStatus,
    Timestamped,
    fk,
    new_id,
    new_slug_id,
    pg_enum,
)


class Project(Base, Timestamped):
    __tablename__ = "projects"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    slug_id: Mapped[str] = mapped_column(String(12), unique=True, default=new_slug_id)  # public id (R79)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    icon: Mapped[str | None] = mapped_column(String(40))
    color: Mapped[str] = mapped_column(String(16), default="#6366f1")
    status: Mapped[ProjectStatus] = mapped_column(
        pg_enum(ProjectStatus, "project_status"), default=ProjectStatus.planned
    )
    health: Mapped[ProjectHealth | None] = mapped_column(pg_enum(ProjectHealth, "project_health"))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    start_date: Mapped[date | None] = mapped_column(Date)
    target_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[float] = mapped_column(Float, default=0)
    milestones: Mapped[list[Milestone]] = relationship(
        back_populates="project", order_by="Milestone.sort_order", lazy="selectin"
    )


class ProjectMember(Base, Timestamped):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[ProjectRole] = mapped_column(
        pg_enum(ProjectRole, "project_role"), default=ProjectRole.member
    )


class Milestone(Base, Timestamped):
    __tablename__ = "milestones"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    target_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[float] = mapped_column(Float, default=0)
    project: Mapped[Project] = relationship(back_populates="milestones")


class Iteration(Base, Timestamped):
    """A team's planning period (R84; never called a cycle). Dates are calendar days, both inclusive."""

    __tablename__ = "iterations"
    __table_args__ = (
        UniqueConstraint("team_id", "number"),
        CheckConstraint("ends_on >= starts_on", name="iterations_dates_check"),
        {"schema": SCHEMA},
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)  # per team, from teams.iteration_seq; never reused
    name: Mapped[str | None] = mapped_column(String(200))
    goal: Mapped[str | None] = mapped_column(Text)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # made by the cadence
