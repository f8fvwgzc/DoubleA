"""agent chats (R82): saved chats with an agent, their messages and attachments

Private to the person who started them. `number` is per person in a workspace (URL `/agents/12`, R79).

Revision ID: c845e4efef6e
Revises: 5b7e9c2d4a61
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c845e4efef6e"
down_revision: str | Sequence[str] | None = "5b7e9c2d4a61"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
S = "work"
NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "agent_chats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("title_set", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("agent_key", sa.String(length=80), nullable=False),
        sa.Column("pinned", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("pin_order", sa.Integer(), nullable=True),
        sa.Column("issue_id", sa.Uuid(), nullable=True),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("effort", sa.String(length=20), nullable=True),
        sa.Column("skills", sa.JSON(), nullable=False),
        sa.Column("approval", sa.String(length=10), server_default="ask", nullable=False),
        sa.Column("last_run_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], [f"{S}.workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], [f"{S}.users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["issue_id"], [f"{S}.issues.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["task_id"], [f"{S}.tasks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "user_id", "number"),
        sa.CheckConstraint("approval IN ('ask', 'auto')", name="agent_chats_approval_check"),
        schema=S,
    )
    op.create_index("ix_agent_chats_owner", "agent_chats", ["workspace_id", "user_id", "updated_at"], schema=S)
    op.create_table(
        "agent_chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["chat_id"], [f"{S}.agent_chats.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("role IN ('user', 'agent', 'error')", name="agent_chat_messages_role_check"),
        schema=S,
    )
    op.create_index("ix_agent_chat_messages_chat", "agent_chat_messages", ["chat_id", "created_at"], schema=S)
    op.create_table(
        "agent_chat_attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=True),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("filename", sa.String(length=300), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.String(length=400), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], [f"{S}.workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], [f"{S}.users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["chat_id"], [f"{S}.agent_chats.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["message_id"], [f"{S}.agent_chat_messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        schema=S,
    )
    op.create_index("ix_work_agent_chat_attachments_user_id", "agent_chat_attachments", ["user_id"], schema=S)
    op.create_index("ix_work_agent_chat_attachments_chat_id", "agent_chat_attachments", ["chat_id"], schema=S)


def downgrade() -> None:
    op.drop_table("agent_chat_attachments", schema=S)
    op.drop_table("agent_chat_messages", schema=S)
    op.drop_table("agent_chats", schema=S)
