"""occ resources (R88 step 3): oce.occ_namespaces and oce.occ_agents, what oce-svc made in OpenClaw Enterprise

One Namespace + Credential Source per workspace (`ws_key` = workspace uuid or 'env'), one Configuration + Agent per
enabled (model, effort). No key is stored: `key_fp` is a fingerprint only.

Revision ID: 63f29630ca85
Revises: c4e1a7b90d52
Create Date: 2026-12-17 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "63f29630ca85"
down_revision: str | Sequence[str] | None = "c4e1a7b90d52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "occ_namespaces",
        sa.Column("ws_key", sa.Text(), nullable=False),
        sa.Column("namespace_id", sa.Text(), nullable=False),
        sa.Column("credential_source_id", sa.Text(), nullable=True),
        sa.Column("key_fp", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("ws_key"),
        schema="oce",
    )
    op.create_table(
        "occ_agents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("ws_key", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("effort", sa.Text(), nullable=False),
        sa.Column("configuration_id", sa.Text(), nullable=False),
        sa.Column("conf_fp", sa.Text(), nullable=False),
        sa.Column("agent_id", sa.Text(), nullable=True),
        sa.Column("deployed_revision_id", sa.Text(), nullable=True),
        sa.Column("deployed_fp", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("deploy_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("agent_id"),
        sa.UniqueConstraint("ws_key", "model", "effort"),
        schema="oce",
    )
    op.create_index(op.f("ix_oce_occ_agents_ws_key"), "occ_agents", ["ws_key"], unique=False, schema="oce")


def downgrade() -> None:
    op.drop_index(op.f("ix_oce_occ_agents_ws_key"), table_name="occ_agents", schema="oce")
    op.drop_table("occ_agents", schema="oce")
    op.drop_table("occ_namespaces", schema="oce")
