"""status Hold (R85): a fixed status between Waiting and Done

Revision ID: a7c3e5f1b285
Revises: 9d3f6a1b2c47
Create Date: 2026-12-17
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a7c3e5f1b285"
down_revision: str | Sequence[str] | None = "9d3f6a1b2c47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostgreSQL 12+ allows ADD VALUE inside the migration's transaction (the value is not used in it).
    op.execute("ALTER TYPE work.status ADD VALUE IF NOT EXISTS 'Hold' AFTER 'Waiting'")


def downgrade() -> None:
    # An enum value cannot be dropped in place: move rows back to Waiting; the unused label stays in the type.
    op.execute("UPDATE work.issues SET status = 'Waiting' WHERE status = 'Hold'")
    op.execute("UPDATE work.tasks SET status = 'Waiting' WHERE status = 'Hold'")
