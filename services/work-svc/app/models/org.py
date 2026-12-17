"""Organization: users, workspaces, members, teams, team members (tables 1-5)."""

import uuid
from datetime import date

from sqlalchemy import Boolean, Date, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .base import (
    SCHEMA,
    EstimateType,
    IterationRollover,
    Role,
    TeamRole,
    Timestamped,
    UserKind,
    fk,
    new_id,
    pg_enum,
)


class User(Base, Timestamped):
    """A person or an AI agent (kind=agent). Agents join workspaces, teams and projects like people."""

    __tablename__ = "users"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    password_hash: Mapped[str | None] = mapped_column(String(300))
    auth_provider: Mapped[str] = mapped_column(String(40), default="local")
    external_id: Mapped[str | None] = mapped_column(String(300))  # Entra object id later
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[UserKind] = mapped_column(
        pg_enum(UserKind, "user_kind"), default=UserKind.human, server_default=UserKind.human.value
    )
    agent_key: Mapped[str | None] = mapped_column(String(80), unique=True)  # oce-svc agent key
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))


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
    role: Mapped[Role] = mapped_column(pg_enum(Role, "role"))


class Team(Base, Timestamped):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("workspace_id", "key"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    key: Mapped[str] = mapped_column(String(10))  # issue prefix: ENG -> ENG-12
    description: Mapped[str | None] = mapped_column(Text)
    color: Mapped[str] = mapped_column(String(16), default="#6366f1")
    estimate_type: Mapped[EstimateType] = mapped_column(
        pg_enum(EstimateType, "estimate_type"), default=EstimateType.fibonacci
    )
    estimate_allow_zero: Mapped[bool] = mapped_column(Boolean, default=False)
    estimate_extended: Mapped[bool] = mapped_column(Boolean, default=False)
    # Iteration cadence (R84). anchor None = not configured: nothing is created automatically.
    iteration_auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    iteration_weeks: Mapped[int] = mapped_column(Integer, default=2, server_default="2")
    iteration_anchor: Mapped[date | None] = mapped_column(Date)
    iteration_ahead: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    iteration_rollover: Mapped[IterationRollover] = mapped_column(
        pg_enum(IterationRollover, "iteration_rollover"),
        default=IterationRollover.review,
        server_default="review",
    )
    iteration_seq: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    iteration_tz: Mapped[str] = mapped_column(
        String(64), default="UTC", server_default="UTC"
    )  # days start here
    issue_seq: Mapped[int] = mapped_column(Integer, default=0)


class TeamMember(Base, Timestamped):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[TeamRole] = mapped_column(pg_enum(TeamRole, "team_role"), default=TeamRole.member)
