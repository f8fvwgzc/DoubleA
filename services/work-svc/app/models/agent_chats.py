"""Agent chats (R82): saved chats with an agent, private to the person who started them.

A chat keeps its settings (agent, model, effort, skills, approval mode, scope) and its messages. Each turn is an
agent run in oce-svc; `agent_chat_messages.run_id` links the reply to it. `number` is the chat's public id in URLs
(`/agent/12`, R79, R85), counted per person in a workspace, so it says nothing about other people's chats.
Attachments can be uploaded before the chat exists (`chat_id` null until the message that sends them).
"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .base import SCHEMA, Timestamped, fk, new_id


class AgentChat(Base, Timestamped):
    __tablename__ = "agent_chats"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", "number"),
        Index("ix_agent_chats_owner", "workspace_id", "user_id", "updated_at"),
        {"schema": SCHEMA},
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"))  # the only one who sees it
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    title_set: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")  # renamed by hand
    agent_key: Mapped[str] = mapped_column(String(80))
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    pin_order: Mapped[int | None] = mapped_column(Integer)
    issue_id: Mapped[uuid.UUID | None] = mapped_column(fk("issues.id", ondelete="SET NULL"))
    task_id: Mapped[uuid.UUID | None] = mapped_column(fk("tasks.id", ondelete="SET NULL"))
    scope: Mapped[dict] = mapped_column(JSON, default=dict)  # {team_id?, project_id?, iteration_id?}
    model: Mapped[str | None] = mapped_column(String(120))
    effort: Mapped[str | None] = mapped_column(String(20))
    skills: Mapped[list] = mapped_column(JSON, default=list)  # oce-svc registry keys
    approval: Mapped[str] = mapped_column(String(10), default="ask", server_default="ask")  # ask | auto
    last_run_id: Mapped[uuid.UUID | None]


class AgentChatMessage(Base):
    __tablename__ = "agent_chat_messages"
    __table_args__ = (Index("ix_agent_chat_messages_chat", "chat_id", "created_at"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    chat_id: Mapped[uuid.UUID] = mapped_column(fk("agent_chats.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))  # user | agent | error
    text: Mapped[str] = mapped_column(Text, default="")
    run_id: Mapped[uuid.UUID | None]  # the agent run that answered (agent / error rows)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentChatAttachment(Base):
    """A file for an agent chat. Same storage as issue attachments (`{ws}/blobs/{sha256}`), but private: never
    announced to the workspace or indexed by context-svc."""

    __tablename__ = "agent_chat_attachments"
    __table_args__ = {"schema": SCHEMA}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(fk("users.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[uuid.UUID | None] = mapped_column(fk("agent_chats.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[uuid.UUID | None] = mapped_column(fk("agent_chat_messages.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    object_key: Mapped[str] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
