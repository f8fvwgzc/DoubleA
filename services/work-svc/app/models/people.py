"""People and UI: views, favorites, notifications, issue subscriptions (tables 16-19)."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, String, Table, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .base import SCHEMA, Timestamped, fk, new_id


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


class Favorite(Base, Timestamped):
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "target_type", "target_id"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    target_type: Mapped[str] = mapped_column(String(20))  # issue | project | view | team | iteration
    target_id: Mapped[uuid.UUID]
    sort_order: Mapped[float] = mapped_column(Float, default=0)


class Notification(Base, Timestamped):
    __tablename__ = "notifications"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))  # assigned | status | comment | mention | lead
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    issue_id: Mapped[uuid.UUID | None] = mapped_column(fk("issues.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(fk("projects.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


issue_subscriptions = Table(
    "issue_subscriptions",
    Base.metadata,
    Column("issue_id", fk("issues.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", fk("users.id", ondelete="CASCADE"), primary_key=True),
    schema=SCHEMA,
)
