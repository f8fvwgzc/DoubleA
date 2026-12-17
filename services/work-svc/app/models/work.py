"""Work: issues, tasks, labels, issue_labels, relations, comments, attachments (tables 9-15)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Column, Date, DateTime, Float, Index, Integer, String, Table, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base
from .base import SCHEMA, RelationType, Status, Timestamped, fk, new_id, pg_enum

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
    team_id: Mapped[uuid.UUID | None] = mapped_column(fk("teams.id", ondelete="CASCADE"))  # None = workspace
    name: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(16), default="#6b7280")


class Issue(Base, Timestamped):
    __tablename__ = "issues"
    __table_args__ = (UniqueConstraint("team_id", "number"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    team_id: Mapped[uuid.UUID] = mapped_column(fk("teams.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(fk("projects.id", ondelete="CASCADE"), index=True)
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(fk("milestones.id", ondelete="SET NULL"))
    iteration_id: Mapped[uuid.UUID | None] = mapped_column(fk("iterations.id", ondelete="SET NULL"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    identifier: Mapped[str] = mapped_column(String(24), index=True)
    task_seq: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # last task number (R79)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(pg_enum(Status, "status"), default=Status.backlog, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    estimate: Mapped[int | None] = mapped_column(Integer)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"), index=True)
    creator_id: Mapped[uuid.UUID] = mapped_column(fk("users.id"))
    due_date: Mapped[date | None] = mapped_column(Date)
    sort_order: Mapped[float] = mapped_column(Float, default=0)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    labels: Mapped[list[Label]] = relationship(secondary=issue_labels, lazy="selectin")


class Task(Base, Timestamped):
    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("issue_id", "number"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)  # per issue; public id below (R79)
    identifier: Mapped[str] = mapped_column(String(32), index=True)  # ENG-12.3
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(pg_enum(Status, "status"), default=Status.backlog)
    estimate: Mapped[int | None] = mapped_column(Integer)
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
    sort_order: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(20), default="human")  # human | agent
    agent_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))  # agent user


class IssueRelation(Base, Timestamped):
    __tablename__ = "issue_relations"
    __table_args__ = (UniqueConstraint("issue_id", "related_issue_id", "type"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    related_issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    type: Mapped[RelationType] = mapped_column(pg_enum(RelationType, "relation_type"))
    creator_id: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))


class Comment(Base, Timestamped):
    __tablename__ = "comments"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(fk("comments.id", ondelete="CASCADE"))
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        fk("users.id", ondelete="SET NULL")
    )  # person or agent
    body: Mapped[str] = mapped_column(Text)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Attachment(Base, Timestamped):
    """An uploaded file on an issue (or one of its tasks). `sha256` of the bytes identifies the content (R78):
    the object is stored once per workspace (`{ws}/blobs/{sha256}`) and a re-upload of the same file is a no-op.
    """

    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_issue_sha256", "issue_id", "sha256"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    issue_id: Mapped[uuid.UUID] = mapped_column(fk("issues.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[uuid.UUID | None] = mapped_column(fk("tasks.id", ondelete="SET NULL"))
    uploader_id: Mapped[uuid.UUID] = mapped_column(fk("users.id"))
    filename: Mapped[str] = mapped_column(String(300))
    path: Mapped[str | None] = mapped_column(String(500))  # folder upload: path inside the folder
    content_type: Mapped[str] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str | None] = mapped_column(String(64))  # None only for uploads before R78
    object_key: Mapped[str] = mapped_column(String(400))
