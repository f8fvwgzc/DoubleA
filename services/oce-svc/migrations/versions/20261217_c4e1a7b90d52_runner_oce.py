"""runner oce (R88): OpenClaw is removed; chat and plan harnesses run on OpenClaw Enterprise (runner key `oce`)

Harness profiles and unfinished runs move from `openclaw` to `oce`. Finished runs keep `openclaw`: they did run there.

Revision ID: c4e1a7b90d52
Revises: 879cf3a38b36
Create Date: 2026-12-17 06:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4e1a7b90d52"
down_revision: str | Sequence[str] | None = "879cf3a38b36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = "('queued','running','waiting','paused')"


def upgrade() -> None:
    op.execute("UPDATE oce.harness_profiles SET runner = 'oce' WHERE runner = 'openclaw'")
    op.execute(f"UPDATE oce.runs SET runner = 'oce' WHERE runner = 'openclaw' AND status IN {ACTIVE}")
    op.execute(
        "UPDATE oce.harness_profiles SET description = replace(description, 'through OpenClaw.', "
        "'through OpenClaw Enterprise.') WHERE key IN ('chat-safe', 'plan-safe')"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE oce.harness_profiles SET description = replace(description, 'through OpenClaw Enterprise.', "
        "'through OpenClaw.') WHERE key IN ('chat-safe', 'plan-safe')"
    )
    op.execute(f"UPDATE oce.runs SET runner = 'openclaw' WHERE runner = 'oce' AND status IN {ACTIVE}")
    op.execute("UPDATE oce.harness_profiles SET runner = 'openclaw' WHERE runner = 'oce'")
