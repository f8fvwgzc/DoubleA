"""Runs, their events, approvals, and agent proposals (R32, R35). Live copies of events go to Redis."""

import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Identity, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base

ACTIVE = ("queued", "running", "waiting", "paused")
DONE = ("succeeded", "failed", "canceled")


class Run(Base):
    """One agent call. Links to work-svc by id only (no cross-schema FKs)."""

    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_ws_created", "workspace_id", "created_at"),
        Index("ix_runs_ws_number", "workspace_id", "number", unique=True),
        Index(
            "ix_runs_active", "status", postgresql_where="status in ('queued','running','waiting','paused')"
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    workspace_id: Mapped[uuid.UUID] = mapped_column(index=True)
    number: Mapped[int] = mapped_column(Integer)  # public "Run #12", per workspace, from RunCounter (R79)
    agent_key: Mapped[str] = mapped_column(String(80), index=True)
    agent_user_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))  # chat | propose | plan | code
    status: Mapped[str] = mapped_column(String(20), default="queued")
    trigger: Mapped[dict] = mapped_column(
        JSON, default=dict
    )  # user_id, issue_id, task_id, project_id, conversation
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    rules: Mapped[dict] = mapped_column(JSON, default=dict)  # Cedar's answer from work-svc (R24)
    harness_key: Mapped[str] = mapped_column(String(80))
    runner: Mapped[str] = mapped_column(String(20))
    prompt_version: Mapped[int | None] = mapped_column(Integer)
    prompt_hash: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(120))  # routed model (R59), e.g. gpt-5.6-terra
    effort: Mapped[str | None] = mapped_column(String(20))  # routed reasoning effort, None = no setting
    session_key: Mapped[str | None] = mapped_column(String(300))
    thread_id: Mapped[str | None] = mapped_column(String(120))  # Codex thread
    output: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSON, default=dict)  # e.g. {"tasks": [...]} or {"pull_request": url}
    error: Mapped[str | None] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(String(120))  # oce-svc instance running it
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunCounter(Base):
    """Last run number handed out per workspace (R79). Numbers are never reused, even if runs are deleted."""

    __tablename__ = "run_counters"
    workspace_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    last_number: Mapped[int] = mapped_column(Integer, default=0)


class RunEvent(Base):
    """Durable copy of the run stream (Redis `oce:run:<id>:events` is the live one). Deltas are coalesced."""

    __tablename__ = "run_events"
    __table_args__ = (Index("ix_run_events_run_seq", "run_id", "seq", unique=True),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[uuid.UUID]
    seq: Mapped[int] = mapped_column(BigInteger)
    type: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    run_id: Mapped[uuid.UUID] = mapped_column(index=True)
    kind: Mapped[str] = mapped_column(String(30))  # command | file_change
    request: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | decided | expired
    decision: Mapped[str | None] = mapped_column(String(30))  # accept | acceptForSession | decline | cancel
    decided_by: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentProposal(Base):
    """An agent that another agent designed (R32). A person accepts it in work-svc; then the normal create flow
    runs. The designer is any agent saved with `can_propose_agents`. There is no such field here: an accepted
    agent never gets the flag by itself."""

    __tablename__ = "agent_proposals"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    workspace_id: Mapped[uuid.UUID] = mapped_column(index=True)
    run_id: Mapped[uuid.UUID | None]
    proposed_by: Mapped[str] = mapped_column(String(80))  # key of the agent that designed it
    key: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    skills: Mapped[list] = mapped_column(JSON, default=list)
    harness_key: Mapped[str] = mapped_column(String(80), default="chat-safe")
    team_ids: Mapped[list] = mapped_column(JSON, default=list)
    project_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | accepted | rejected
    decided_by: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
