"""run numbers (R79): runs.number per workspace, from oce.run_counters

Existing runs are numbered by created_at (then id) inside each workspace; the counters start after them.

Revision ID: 879cf3a38b36
Revises: 9da941470e9c
Create Date: 2026-12-17 00:45:53.065944
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "879cf3a38b36"
down_revision: str | Sequence[str] | None = "9da941470e9c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_counters",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("last_number", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("workspace_id"),
        schema="oce",
    )
    op.add_column("runs", sa.Column("number", sa.Integer(), nullable=True), schema="oce")
    op.execute(
        """
        UPDATE oce.runs r SET number = n.rn
        FROM (SELECT id, row_number() OVER (PARTITION BY workspace_id ORDER BY created_at, id) AS rn
              FROM oce.runs) n
        WHERE r.id = n.id
        """
    )
    op.execute(
        """
        INSERT INTO oce.run_counters (workspace_id, last_number)
        SELECT workspace_id, max(number) FROM oce.runs GROUP BY workspace_id
        """
    )
    op.alter_column("runs", "number", nullable=False, schema="oce")
    op.create_index("ix_runs_ws_number", "runs", ["workspace_id", "number"], unique=True, schema="oce")


def downgrade() -> None:
    op.drop_index("ix_runs_ws_number", table_name="runs", schema="oce")
    op.drop_column("runs", "number", schema="oce")
    op.drop_table("run_counters", schema="oce")
