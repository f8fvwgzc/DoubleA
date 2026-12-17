"""agents in oce (R90): every DoubleA agent is its own OpenClaw Enterprise Agent

`oce.agents` (the registry) gets the agent's home workspace and its own model and effort. `oce.occ_agents` is keyed
by the agent key now: the old rows (one per enabled model and effort) are deleted, and the next reconcile removes
their Agents from OCE and makes one Agent per active agent.

Revision ID: a90c1e5d7b24
Revises: 63f29630ca85
Create Date: 2026-12-17 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a90c1e5d7b24"
down_revision: str | Sequence[str] | None = "63f29630ca85"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("workspace_id", sa.Uuid(), nullable=True), schema="oce")
    op.add_column("agents", sa.Column("model", sa.String(length=120), nullable=True), schema="oce")
    op.add_column("agents", sa.Column("effort", sa.String(length=20), nullable=True), schema="oce")
    op.create_index(
        op.f("ix_oce_agents_workspace_id"), "agents", ["workspace_id"], unique=False, schema="oce"
    )

    # The table is empty after the DELETE, so the new NOT NULL column needs no default.
    op.execute("DELETE FROM oce.occ_agents")
    op.add_column("occ_agents", sa.Column("agent_key", sa.Text(), nullable=False), schema="oce")
    op.drop_constraint("occ_agents_ws_key_model_effort_key", "occ_agents", schema="oce", type_="unique")
    op.create_unique_constraint(
        "occ_agents_ws_key_agent_key_key", "occ_agents", ["ws_key", "agent_key"], schema="oce"
    )


def downgrade() -> None:
    op.execute("DELETE FROM oce.occ_agents")  # rows per agent cannot become rows per (model, effort)
    op.drop_constraint("occ_agents_ws_key_agent_key_key", "occ_agents", schema="oce", type_="unique")
    op.drop_column("occ_agents", "agent_key", schema="oce")
    op.create_unique_constraint(
        "occ_agents_ws_key_model_effort_key", "occ_agents", ["ws_key", "model", "effort"], schema="oce"
    )

    op.drop_index(op.f("ix_oce_agents_workspace_id"), table_name="agents", schema="oce")
    op.drop_column("agents", "effort", schema="oce")
    op.drop_column("agents", "model", schema="oce")
    op.drop_column("agents", "workspace_id", schema="oce")
