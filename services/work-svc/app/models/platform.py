"""Platform: activity log (sync feed), agents (principals), artifacts (tables 20, 21, artifacts)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Identity,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .base import SCHEMA, Timestamped, Visibility, fk, new_id, pg_enum


class ActivityLog(Base):
    """Every write. `id` is the sync_id the realtime stream and the client cache use."""

    __tablename__ = "activity_log"
    __table_args__ = (Index("ix_activity_ws_id", "workspace_id", "id"), {"schema": SCHEMA})
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[uuid.UUID]
    action: Mapped[str] = mapped_column(String(20))  # created | updated | deleted
    changes: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Artifact(Base, Timestamped):
    """Output of an agent run (OCE or Codex app-server) on an issue or task. Never public (R13)."""

    __tablename__ = "artifacts"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(fk("tasks.id", ondelete="SET NULL"))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(40))  # code | patch | report | file | log
    title: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(120), default="text/plain")
    size: Mapped[int] = mapped_column(Integer, default=0)
    object_key: Mapped[str | None] = mapped_column(String(400))
    visibility: Mapped[Visibility] = mapped_column(pg_enum(Visibility, "visibility"), default=Visibility.team)
