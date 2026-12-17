"""Connected repositories (R28) and workspace secrets (R31): tables 23 and 24."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from .base import SCHEMA, Timestamped, fk, new_id, pg_enum


class RepoProvider(enum.StrEnum):
    github = "github"
    local = "local"  # dev only: a folder under REPO_LOCAL_ROOTS


class RepoStatus(enum.StrEnum):
    pending = "pending"
    indexing = "indexing"
    ready = "ready"
    error = "error"


class SecretKind(enum.StrEnum):
    openai_api_key = "openai_api_key"  # OpenClaw Enterprise / Codex app-server for this workspace
    github_app = "github_app"  # JSON {app_id, private_key, installation_id?}


class Repository(Base, Timestamped):
    """A code repository the context graph indexes. Postgres owns the row; context-svc the knowledge."""

    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("workspace_id", "provider", "full_name"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"), index=True)
    team_id: Mapped[uuid.UUID | None] = mapped_column(fk("teams.id", ondelete="SET NULL"))
    provider: Mapped[RepoProvider] = mapped_column(pg_enum(RepoProvider, "repo_provider"))
    full_name: Mapped[str] = mapped_column(String(200))  # owner/name, or a label for local
    installation_id: Mapped[int | None] = mapped_column(BigInteger)
    default_branch: Mapped[str | None] = mapped_column(String(200))
    local_path: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[RepoStatus] = mapped_column(pg_enum(RepoStatus, "repo_status"), default=RepoStatus.pending)
    status_detail: Mapped[str | None] = mapped_column(String(500))
    head_sha: Mapped[str | None] = mapped_column(String(64))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))


class WorkspaceSecret(Base, Timestamped):
    """Encrypted at rest (Fernet, key from SECRETS_KEY). The API only ever returns `hint`."""

    __tablename__ = "workspace_secrets"
    __table_args__ = (UniqueConstraint("workspace_id", "kind"), {"schema": SCHEMA})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    workspace_id: Mapped[uuid.UUID] = mapped_column(fk("workspaces.id", ondelete="CASCADE"))
    kind: Mapped[SecretKind] = mapped_column(pg_enum(SecretKind, "secret_kind"))
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    hint: Mapped[str] = mapped_column(String(80))  # e.g. "sk-…a1b2" or "app 123456"
    updated_by: Mapped[uuid.UUID | None] = mapped_column(fk("users.id", ondelete="SET NULL"))
