"""iterations, not cycles (R84): rename cycles -> iterations, issues.cycle_id -> iteration_id, team cadence

Data is kept: starts_at/ends_at become the calendar days starts_on/ends_on, completed_at becomes closed_at.
Teams get the cadence (not configured: no anchor), iteration_seq continues after the highest number.

Revision ID: 5b7e9c2d4a61
Revises: 8e4d2b6a1c90
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5b7e9c2d4a61"
down_revision: str | Sequence[str] | None = "8e4d2b6a1c90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLLOVER = postgresql.ENUM(
    "next", "backlog", "review", name="iteration_rollover", schema="work", create_type=False
)


def _rename_constraints(table: str, old: str, new: str) -> None:
    """Postgres keeps constraint names on rename (and 18 names NOT NULL ones too): rename every `old*` one."""
    op.execute(f"""
        DO $$ DECLARE c record; BEGIN
          FOR c IN SELECT conname FROM pg_constraint
                   WHERE conrelid = 'work.{table}'::regclass AND conname LIKE '{old}%' LOOP
            EXECUTE format('ALTER TABLE work.{table} RENAME CONSTRAINT %I TO %I',
                           c.conname, '{new}' || substr(c.conname, {len(old) + 1}));
          END LOOP;
        END $$;
        """)


def upgrade() -> None:
    # cycles -> iterations
    op.rename_table("cycles", "iterations", schema="work")
    _rename_constraints("iterations", "cycles_", "iterations_")
    op.execute("ALTER INDEX work.ix_work_cycles_team_id RENAME TO ix_work_iterations_team_id")
    op.add_column("iterations", sa.Column("goal", sa.Text(), nullable=True), schema="work")
    op.add_column(
        "iterations", sa.Column("auto", sa.Boolean(), server_default="false", nullable=False), schema="work"
    )
    op.add_column("iterations", sa.Column("starts_on", sa.Date(), nullable=True), schema="work")
    op.add_column("iterations", sa.Column("ends_on", sa.Date(), nullable=True), schema="work")
    op.execute("UPDATE work.iterations SET starts_on = (starts_at AT TIME ZONE 'UTC')::date, "
               "ends_on = greatest((ends_at AT TIME ZONE 'UTC')::date, (starts_at AT TIME ZONE 'UTC')::date)")  # fmt: skip
    op.alter_column("iterations", "starts_on", nullable=False, schema="work")
    op.alter_column("iterations", "ends_on", nullable=False, schema="work")
    op.drop_column("iterations", "starts_at", schema="work")
    op.drop_column("iterations", "ends_at", schema="work")
    op.alter_column("iterations", "completed_at", new_column_name="closed_at", schema="work")
    op.create_check_constraint("iterations_dates_check", "iterations", "ends_on >= starts_on", schema="work")

    # issues.cycle_id -> iteration_id
    op.alter_column("issues", "cycle_id", new_column_name="iteration_id", schema="work")
    op.execute("ALTER TABLE work.issues RENAME CONSTRAINT issues_cycle_id_fkey TO issues_iteration_id_fkey")
    op.execute("ALTER INDEX work.ix_work_issues_cycle_id RENAME TO ix_work_issues_iteration_id")

    # team cadence
    ROLLOVER.create(op.get_bind(), checkfirst=True)
    op.drop_column("teams", "cycles_enabled", schema="work")
    op.alter_column(
        "teams", "cycle_weeks", new_column_name="iteration_weeks", server_default="2", schema="work"
    )
    _rename_constraints("teams", "teams_cycle_weeks", "teams_iteration_weeks")
    op.add_column(
        "teams",
        sa.Column("iteration_auto", sa.Boolean(), server_default="false", nullable=False),
        schema="work",
    )
    op.add_column("teams", sa.Column("iteration_anchor", sa.Date(), nullable=True), schema="work")
    op.add_column(
        "teams", sa.Column("iteration_ahead", sa.Integer(), server_default="3", nullable=False), schema="work"
    )
    op.add_column(
        "teams",
        sa.Column("iteration_rollover", ROLLOVER, server_default="review", nullable=False),
        schema="work",
    )
    op.add_column(
        "teams", sa.Column("iteration_seq", sa.Integer(), server_default="0", nullable=False), schema="work"
    )
    op.execute("UPDATE work.teams t SET iteration_seq = m.top "
               "FROM (SELECT team_id, max(number) AS top FROM work.iterations GROUP BY team_id) m WHERE m.team_id = t.id")  # fmt: skip

    # stored names
    op.execute("UPDATE work.activity_log SET entity_type = 'iteration' WHERE entity_type = 'cycle'")
    op.execute("UPDATE work.favorites SET target_type = 'iteration' WHERE target_type = 'cycle'")


def downgrade() -> None:
    op.execute("UPDATE work.favorites SET target_type = 'cycle' WHERE target_type = 'iteration'")
    op.execute("UPDATE work.activity_log SET entity_type = 'cycle' WHERE entity_type = 'iteration'")
    for col in (
        "iteration_seq",
        "iteration_rollover",
        "iteration_ahead",
        "iteration_anchor",
        "iteration_auto",
    ):
        op.drop_column("teams", col, schema="work")
    _rename_constraints("teams", "teams_iteration_weeks", "teams_cycle_weeks")
    op.alter_column(
        "teams", "iteration_weeks", new_column_name="cycle_weeks", server_default=None, schema="work"
    )
    op.add_column(
        "teams",
        sa.Column("cycles_enabled", sa.Boolean(), server_default="true", nullable=False),
        schema="work",
    )
    ROLLOVER.drop(op.get_bind(), checkfirst=True)

    op.execute("ALTER INDEX work.ix_work_issues_iteration_id RENAME TO ix_work_issues_cycle_id")
    op.execute("ALTER TABLE work.issues RENAME CONSTRAINT issues_iteration_id_fkey TO issues_cycle_id_fkey")
    op.alter_column("issues", "iteration_id", new_column_name="cycle_id", schema="work")

    op.drop_constraint("iterations_dates_check", "iterations", schema="work", type_="check")
    op.alter_column("iterations", "closed_at", new_column_name="completed_at", schema="work")
    op.add_column(
        "iterations", sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True), schema="work"
    )
    op.add_column(
        "iterations", sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True), schema="work"
    )
    op.execute("UPDATE work.iterations SET starts_at = starts_on::timestamp AT TIME ZONE 'UTC', "
               "ends_at = ends_on::timestamp AT TIME ZONE 'UTC'")  # fmt: skip
    op.alter_column("iterations", "starts_at", nullable=False, schema="work")
    op.alter_column("iterations", "ends_at", nullable=False, schema="work")
    for col in ("ends_on", "starts_on", "auto", "goal"):
        op.drop_column("iterations", col, schema="work")
    op.execute("ALTER INDEX work.ix_work_iterations_team_id RENAME TO ix_work_cycles_team_id")
    _rename_constraints("iterations", "iterations_", "cycles_")
    op.rename_table("iterations", "cycles", schema="work")
