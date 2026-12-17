"""agents are users (R23): users.kind/agent_key/description/created_by; drop the agents table

Revision ID: 685873c5841d
Revises: c36899d8f803
Create Date: 2026-12-16 22:03:54.091920

Agents created through oce-svc / OpenClaw are rows in `users` (kind = agent) and join workspaces,
teams and projects through the normal member tables. Columns that pointed at `agents` now point at
`users`, or go away where the user column already says who acted (author_id, actor_user_id).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "685873c5841d"
down_revision: str | Sequence[str] | None = "c36899d8f803"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "work"
user_kind = postgresql.ENUM("human", "agent", name="user_kind", schema=S, create_type=False)


def upgrade() -> None:
    postgresql.ENUM("human", "agent", name="user_kind", schema=S).create(op.get_bind(), checkfirst=True)
    op.add_column("users", sa.Column("kind", user_kind, server_default="human", nullable=False), schema=S)
    op.add_column("users", sa.Column("agent_key", sa.String(80), nullable=True), schema=S)
    op.add_column("users", sa.Column("description", sa.Text(), nullable=True), schema=S)
    op.add_column("users", sa.Column("created_by", sa.Uuid(), nullable=True), schema=S)
    op.create_unique_constraint("users_agent_key_key", "users", ["agent_key"], schema=S)
    op.create_foreign_key(
        "users_created_by_fkey", "users", "users", ["created_by"], ["id"],
        source_schema=S, referent_schema=S, ondelete="SET NULL",
    )  # fmt: skip

    # The agent who did it is now a user row.
    for table in ("tasks", "artifacts"):
        op.drop_constraint(f"{table}_agent_id_fkey", table, schema=S, type_="foreignkey")
        op.create_foreign_key(
            f"{table}_agent_id_fkey", table, "users", ["agent_id"], ["id"],
            source_schema=S, referent_schema=S, ondelete="SET NULL",
        )  # fmt: skip
    op.drop_column("comments", "agent_id", schema=S)  # author_id is the agent
    op.drop_column("notifications", "actor_agent_id", schema=S)  # actor_user_id is the agent
    op.drop_column("activity_log", "actor_agent_id", schema=S)  # actor_user_id is the agent
    op.drop_table("agents", schema=S)


def downgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey(f"{S}.workspaces.id", ondelete="CASCADE")),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("model", sa.String(120)),
        sa.Column("oce_agent_id", sa.String(200)),
        sa.Column("registered_by", sa.Uuid(), sa.ForeignKey(f"{S}.users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace_id", "key"),
        schema=S,
    )
    for table, col in (
        ("activity_log", "actor_agent_id"),
        ("notifications", "actor_agent_id"),
        ("comments", "agent_id"),
    ):
        fk = sa.ForeignKey(f"{S}.agents.id", ondelete="SET NULL")
        op.add_column(table, sa.Column(col, sa.Uuid(), fk), schema=S)
    for table in ("tasks", "artifacts"):
        op.execute(f"UPDATE {S}.{table} SET agent_id = NULL")
        op.drop_constraint(f"{table}_agent_id_fkey", table, schema=S, type_="foreignkey")
        op.create_foreign_key(
            f"{table}_agent_id_fkey", table, "agents", ["agent_id"], ["id"],
            source_schema=S, referent_schema=S, ondelete="SET NULL",
        )  # fmt: skip
    op.execute(f"DELETE FROM {S}.users WHERE kind = 'agent'")
    op.drop_constraint("users_created_by_fkey", "users", schema=S, type_="foreignkey")
    op.drop_constraint("users_agent_key_key", "users", schema=S, type_="unique")
    for col in ("created_by", "description", "agent_key", "kind"):
        op.drop_column("users", col, schema=S)
    user_kind.drop(op.get_bind(), checkfirst=True)
