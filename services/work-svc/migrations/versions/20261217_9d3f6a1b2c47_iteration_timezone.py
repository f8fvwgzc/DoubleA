"""iteration timezone (R84): the team's iteration days start at midnight in this IANA zone, not UTC

Revision ID: 9d3f6a1b2c47
Revises: c845e4efef6e
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9d3f6a1b2c47"
down_revision: str | Sequence[str] | None = "c845e4efef6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "teams", sa.Column("iteration_tz", sa.String(64), server_default="UTC", nullable=False), schema="work"
    )


def downgrade() -> None:
    op.drop_column("teams", "iteration_tz", schema="work")
