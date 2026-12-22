"""Agents that reach people first (R92, docs/OCE-API.md#proactive): schedules, and the messages that go to channels.

A channel itself is a `Resource` of kind `channel` (models/control.py), so its secret is kept like any other one.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .registry import Stamped


class Schedule(Base, Stamped):
    """A question that an agent is asked by itself at some times. One of `cron`, `every_s` and `at` is set."""

    __tablename__ = "schedules"
    __table_args__ = (UniqueConstraint("space_id", "key"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    space_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spaces.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(60))
    agent: Mapped[str] = mapped_column(String(60))  # the agent's key in the namespace
    message: Mapped[str] = mapped_column(Text)
    cron: Mapped[str | None] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    every_s: Mapped[int | None] = mapped_column(Integer)
    at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    channels: Mapped[list] = mapped_column(JSONB, default=list)
    send: Mapped[str] = mapped_column(String(20), default="always")  # | when_needed
    remember: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    on_behalf_of: Mapped[str | None] = mapped_column(String(200))
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    created_by: Mapped[str] = mapped_column(String(80))  # the client whose question it is
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # None: never again
    try_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )  # later than next_at: again
    open_run: Mapped[uuid.UUID | None]  # its answer is not sent yet
    last_run: Mapped[uuid.UUID | None]
    last_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None] = mapped_column(Text)
    failures: Mapped[int] = mapped_column(Integer, default=0)  # in a row


class Delivery(Base):
    """One message for one channel: stored with what it tells, then sent (features/delivery.py)."""

    __tablename__ = "deliveries"
    __table_args__ = (
        Index("ix_deliveries_space_at", "space_id", "created_at"),
        Index("ix_deliveries_due", "next_at", postgresql_where=text("status = 'pending'")),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    space_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spaces.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(60))
    type: Mapped[str] = mapped_column(String(40))
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | sent | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
