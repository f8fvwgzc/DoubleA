"""public ids: task number + identifier (ENG-12.3), issue task_seq, project slug_id (R79)

UUIDv7 stays the key everywhere; these are what URLs and screens show.
Existing rows are backfilled: tasks are numbered per issue in their list order, projects get a random 12-hex slug_id.

Revision ID: 8e4d2b6a1c90
Revises: 3f1c2a9b7d10
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8e4d2b6a1c90"
down_revision: str | Sequence[str] | None = "3f1c2a9b7d10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "issues", sa.Column("task_seq", sa.Integer(), server_default="0", nullable=False), schema="work"
    )
    op.add_column("tasks", sa.Column("number", sa.Integer(), nullable=True), schema="work")
    op.add_column("tasks", sa.Column("identifier", sa.String(length=32), nullable=True), schema="work")
    op.execute("""
        UPDATE work.tasks t SET number = n.num, identifier = i.identifier || '.' || n.num
        FROM (SELECT id, row_number() OVER (PARTITION BY issue_id ORDER BY sort_order, created_at, id) AS num
              FROM work.tasks) n, work.issues i
        WHERE n.id = t.id AND i.id = t.issue_id
        """)
    op.execute(
        "UPDATE work.issues i SET task_seq = m.top "
        "FROM (SELECT issue_id, max(number) AS top FROM work.tasks GROUP BY issue_id) m WHERE m.issue_id = i.id"
    )
    op.alter_column("tasks", "number", nullable=False, schema="work")
    op.alter_column("tasks", "identifier", nullable=False, schema="work")
    op.create_unique_constraint("tasks_issue_id_number_key", "tasks", ["issue_id", "number"], schema="work")
    op.create_index(op.f("ix_work_tasks_identifier"), "tasks", ["identifier"], unique=False, schema="work")

    op.add_column("projects", sa.Column("slug_id", sa.String(length=12), nullable=True), schema="work")
    op.execute("UPDATE work.projects SET slug_id = substr(md5(random()::text || id::text), 1, 12)")
    op.alter_column("projects", "slug_id", nullable=False, schema="work")
    op.create_unique_constraint("projects_slug_id_key", "projects", ["slug_id"], schema="work")


def downgrade() -> None:
    op.drop_constraint("projects_slug_id_key", "projects", schema="work", type_="unique")
    op.drop_column("projects", "slug_id", schema="work")
    op.drop_index(op.f("ix_work_tasks_identifier"), table_name="tasks", schema="work")
    op.drop_constraint("tasks_issue_id_number_key", "tasks", schema="work", type_="unique")
    op.drop_column("tasks", "identifier", schema="work")
    op.drop_column("tasks", "number", schema="work")
    op.drop_column("issues", "task_seq", schema="work")
