"""attachments: sha256 of the content, folder path, task (R77, R78)

Revision ID: 3f1c2a9b7d10
Revises: bd23acbdca74
Create Date: 2026-12-17 01:00:00

`sha256` identifies an upload's content: a re-upload of the same file is a no-op and the same bytes are stored,
extracted and embedded once. Rows from before have no hash (NULL) and keep their object keys.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3f1c2a9b7d10"
down_revision: str | Sequence[str] | None = "bd23acbdca74"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "work"


def upgrade() -> None:
    op.add_column("attachments", sa.Column("sha256", sa.String(64), nullable=True), schema=S)
    op.add_column("attachments", sa.Column("path", sa.String(500), nullable=True), schema=S)
    op.add_column("attachments", sa.Column("task_id", sa.Uuid(), nullable=True), schema=S)
    op.create_foreign_key(
        "attachments_task_id_fkey", "attachments", "tasks", ["task_id"], ["id"],
        source_schema=S, referent_schema=S, ondelete="SET NULL",
    )  # fmt: skip
    op.create_index("ix_attachments_issue_sha256", "attachments", ["issue_id", "sha256"], schema=S)


def downgrade() -> None:
    op.drop_index("ix_attachments_issue_sha256", table_name="attachments", schema=S)
    op.drop_constraint("attachments_task_id_fkey", "attachments", schema=S, type_="foreignkey")
    op.drop_column("attachments", "task_id", schema=S)
    op.drop_column("attachments", "path", schema=S)
    op.drop_column("attachments", "sha256", schema=S)
