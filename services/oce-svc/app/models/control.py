"""Tables of the control API (R91, docs/OCE-API.md): API clients, namespaces and what they hold, task groups.

A control namespace (`Space`) takes the place of a work-svc workspace: its id is the `workspace_id` of its agents
and runs, so the OCE sync, the run queue and the event stream work on it unchanged. work-svc does not know it.
Secrets are Fernet text (utils/crypto.py); no column holds a readable one.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .registry import Stamped

KINDS = ("service", "repository", "plugin", "channel")  # Resource.kind
GROUP_LIVE = ("running", "paused", "canceling")
GROUP_DONE = ("succeeded", "failed", "canceled")
TASK_WAITING = ("pending", "ready")
TASK_LIVE = ("running", "in_review")
TASK_DONE = ("succeeded", "failed", "skipped", "canceled")


class ApiClient(Base, Stamped):
    """A service that calls /v1. `namespaces` None: every namespace."""

    __tablename__ = "api_clients"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_hint: Mapped[str] = mapped_column(String(12))
    scopes: Mapped[list] = mapped_column(JSONB, default=list)  # read | run | configure | admin
    namespaces: Mapped[list | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | revoked


class Space(Base, Stamped):
    """A namespace of the control API: one team, one project, or both."""

    __tablename__ = "spaces"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    key: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    labels: Mapped[dict] = mapped_column(JSONB, default=dict)
    limits: Mapped[dict] = mapped_column(JSONB, default=dict)  # only what differs from the installation
    openai: Mapped[dict] = mapped_column(JSONB, default=dict)  # base_url, models, default_model, key_hint
    openai_secret: Mapped[str | None] = mapped_column(Text)
    authz: Mapped[dict | None] = mapped_column(JSONB)  # None: the installation's authz-svc
    authz_secret: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | deleting


class Resource(Base, Stamped):
    """What a namespace configures besides agents, skills and sandboxes: service adapters, repositories, plugins,
    channels (R92)."""

    __tablename__ = "resources"
    space_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    spec: Mapped[dict] = mapped_column(JSONB, default=dict)
    secret: Mapped[str | None] = mapped_column(Text)
    secret_hint: Mapped[str | None] = mapped_column(String(12))


class TaskGroup(Base, Stamped):
    """Tasks that belong together, with prerequisites between them (features/task_rules.py)."""

    __tablename__ = "task_groups"
    __table_args__ = (
        UniqueConstraint("space_id", "idempotency_key"),
        Index(
            "ix_task_groups_live",
            "status",
            postgresql_where=text("status in ('running','paused','canceling')"),
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    space_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    context: Mapped[str] = mapped_column(Text, default="")  # goes to every task
    status: Mapped[str] = mapped_column(String(20), default="running")
    max_parallel: Mapped[int] = mapped_column(Integer)
    on_failure: Mapped[str] = mapped_column(String(20), default="skip_dependents")
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(200))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(80))
    on_behalf_of: Mapped[str | None] = mapped_column(String(200))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cleaned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # its work folders were deleted


class Task(Base, Stamped):
    __tablename__ = "tasks"
    __table_args__ = (UniqueConstraint("group_id", "key"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("task_groups.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(60))
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str] = mapped_column(Text)
    agent: Mapped[str] = mapped_column(String(60))  # the agent's key in the namespace
    kind: Mapped[str] = mapped_column(String(10))  # code (Codex) | ask (the agent in OpenClaw Enterprise)
    sandbox: Mapped[str | None] = mapped_column(String(60))
    repository: Mapped[str | None] = mapped_column(String(60))
    depends_on: Mapped[list] = mapped_column(JSONB, default=list)
    run_if: Mapped[str] = mapped_column(String(20), default="all_succeeded")  # | all_finished
    priority: Mapped[int] = mapped_column(Integer, default=0)
    review: Mapped[str] = mapped_column(String(10), default="none")  # none | person
    max_attempts: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    attempt: Mapped[int] = mapped_column(Integer, default=0)  # runs started so far, reworks included
    failures: Mapped[int] = mapped_column(Integer, default=0)  # failed runs: at most max_attempts
    feedback: Mapped[str | None] = mapped_column(Text)  # what the next attempt is told
    run_id: Mapped[uuid.UUID | None]
    output: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    """Who changed what through /v1, and every answer of the authz-svc. Never a secret."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_space_at", "space_id", "at"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    space_id: Mapped[uuid.UUID | None]
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(300))
    outcome: Mapped[str] = mapped_column(String(20))  # ok | allow | deny | ask | error
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)


class BootstrapItem(Base):
    """What the bootstrap file last applied (control/bootstrap.py): an item is applied again when it changes."""

    __tablename__ = "bootstrap_items"
    path: Mapped[str] = mapped_column(String(300), primary_key=True)
    hash: Mapped[str] = mapped_column(String(64))
    applied_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
