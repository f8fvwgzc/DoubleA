"""control api (R91): any service can configure and use oce-svc through /v1 (docs/OCE-API.md)

New tables: API clients, namespaces (`spaces`) and what they hold (`resources`), task groups and their tasks, the audit
log, and what the bootstrap file applied. Agents get their list of tools and Codex plugins, harness profiles their own
sandbox image and size. Nothing that work-svc uses changes: the new columns are empty for its rows.

Revision ID: 379b10416b0e
Revises: a90c1e5d7b24
Create Date: 2026-12-20 15:45:39.857566
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "379b10416b0e"
down_revision: str | Sequence[str] | None = "a90c1e5d7b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "api_clients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("key_hint", sa.String(length=12), nullable=False),
        sa.Column("scopes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("namespaces", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
        sa.UniqueConstraint("name"),
        schema="oce",
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("space_id", sa.Uuid(), nullable=True),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target", sa.String(length=300), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="oce",
    )
    op.create_index(
        "ix_audit_events_space_at", "audit_events", ["space_id", "at"], unique=False, schema="oce"
    )
    op.create_table(
        "bootstrap_items",
        sa.Column("path", sa.String(length=300), nullable=False),
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("path"),
        schema="oce",
    )
    op.create_table(
        "spaces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=63), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("labels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("openai", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("openai_secret", sa.Text(), nullable=True),
        sa.Column("authz", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("authz_secret", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
        schema="oce",
    )
    op.create_table(
        "resources",
        sa.Column("space_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("secret", sa.Text(), nullable=True),
        sa.Column("secret_hint", sa.String(length=12), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["space_id"], ["oce.spaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("space_id", "kind", "key"),
        schema="oce",
    )
    op.create_table(
        "task_groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("space_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("max_parallel", sa.Integer(), nullable=False),
        sa.Column("on_failure", sa.String(length=20), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("on_behalf_of", sa.String(length=200), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleaned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["space_id"], ["oce.spaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "idempotency_key"),
        schema="oce",
    )
    op.create_index(
        op.f("ix_oce_task_groups_space_id"), "task_groups", ["space_id"], unique=False, schema="oce"
    )
    op.create_index(
        "ix_task_groups_live",
        "task_groups",
        ["status"],
        unique=False,
        schema="oce",
        postgresql_where=sa.text("status in ('running','paused','canceling')"),
    )
    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("agent", sa.String(length=60), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("sandbox", sa.String(length=60), nullable=True),
        sa.Column("repository", sa.String(length=60), nullable=True),
        sa.Column("depends_on", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("run_if", sa.String(length=20), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("review", sa.String(length=10), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("output", sa.Text(), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["oce.task_groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_id", "key"),
        schema="oce",
    )
    op.create_index(op.f("ix_oce_tasks_group_id"), "tasks", ["group_id"], unique=False, schema="oce")
    op.add_column("agents", sa.Column("tools", sa.JSON(), server_default="[]", nullable=False), schema="oce")
    op.add_column(
        "agents", sa.Column("plugins", sa.JSON(), server_default="[]", nullable=False), schema="oce"
    )
    op.add_column("harness_profiles", sa.Column("image", sa.String(length=300), nullable=True), schema="oce")
    op.add_column("harness_profiles", sa.Column("cpus", sa.String(length=10), nullable=True), schema="oce")
    op.add_column("harness_profiles", sa.Column("memory", sa.String(length=10), nullable=True), schema="oce")


def downgrade() -> None:
    op.drop_column("harness_profiles", "memory", schema="oce")
    op.drop_column("harness_profiles", "cpus", schema="oce")
    op.drop_column("harness_profiles", "image", schema="oce")
    op.drop_column("agents", "plugins", schema="oce")
    op.drop_column("agents", "tools", schema="oce")
    op.drop_index(op.f("ix_oce_tasks_group_id"), table_name="tasks", schema="oce")
    op.drop_table("tasks", schema="oce")
    op.drop_index(
        "ix_task_groups_live",
        table_name="task_groups",
        schema="oce",
        postgresql_where=sa.text("status in ('running','paused','canceling')"),
    )
    op.drop_index(op.f("ix_oce_task_groups_space_id"), table_name="task_groups", schema="oce")
    op.drop_table("task_groups", schema="oce")
    op.drop_table("resources", schema="oce")
    op.drop_table("spaces", schema="oce")
    op.drop_table("bootstrap_items", schema="oce")
    op.drop_index("ix_audit_events_space_at", table_name="audit_events", schema="oce")
    op.drop_table("audit_events", schema="oce")
    op.drop_table("api_clients", schema="oce")
