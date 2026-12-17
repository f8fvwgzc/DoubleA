"""Repositories (R28), Organization settings (R58, R59), search (R30)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..models import RepoProvider, RepoStatus
from .session import ORM


class RepositoryOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    team_id: uuid.UUID | None
    provider: RepoProvider
    full_name: str
    installation_id: int | None
    default_branch: str | None
    local_path: str | None
    status: RepoStatus
    status_detail: str | None
    head_sha: str | None
    indexed_at: datetime | None
    created_by: uuid.UUID | None
    created_at: datetime


class RepositoryCreate(BaseModel):
    provider: RepoProvider = RepoProvider.github
    full_name: str = Field(min_length=3, max_length=200, pattern=r"^[\w.-]+/[\w.-]+$")
    team_id: uuid.UUID | None = None
    installation_id: int | None = None
    default_branch: str | None = Field(default=None, max_length=200)
    local_path: str | None = Field(default=None, max_length=1000)


class SecretState(BaseModel):
    set: bool
    hint: str | None = None
    updated_at: datetime | None = None


Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]


class ModelInfo(BaseModel):
    id: str
    created: int  # unix time the provider published it
    owned_by: str | None = None


class ModelChoice(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    efforts: list[Effort] = []  # reasoning efforts this model may use; empty = no reasoning setting
    default_effort: Effort | None = None


class OpenAIOut(BaseModel):
    """No key here: only the connection and the admin's model choice."""

    base_url: str
    catalog: list[ModelInfo] = []
    models: list[ModelChoice] = []  # enabled: the only models oce-svc may use
    default_model: str | None = None
    fetched_at: datetime | None = None
    recent_days: int = 90


class SettingsOut(BaseModel):
    openai_api_key: SecretState
    openai: OpenAIOut | None = None  # None when unset or NON_AGENTIC=TRUE
    github_app: SecretState
    github_app_id: str | None = None
    github_installation_id: int | None = None


class OpenAIKeyIn(BaseModel):
    """Key optional when only the base URL changes (the saved key is reused). Saving checks the key."""

    api_key: str | None = Field(default=None, min_length=8, max_length=400)
    base_url: str = Field(default="https://api.openai.com/v1", min_length=8, max_length=300)


class OpenAIModelsIn(BaseModel):
    models: list[ModelChoice] = Field(default_factory=list, max_length=60)
    default_model: str | None = None


class GitHubAppIn(BaseModel):
    app_id: str = Field(min_length=1, max_length=40, pattern=r"^\d+$")
    private_key: str = Field(min_length=100, max_length=20000)
    installation_id: int | None = None


class SearchAttachment(BaseModel):
    id: uuid.UUID
    filename: str
    path: str | None = None
    issue_id: uuid.UUID
    task_id: uuid.UUID | None = None


class SearchHit(BaseModel):
    kind: str
    id: str
    title: str
    score: float
    legs: list[str] = []
    snippet: str | None = None
    path: str | None = None
    line: int | None = None
    identifier: str | None = None
    repo: str | None = None
    attachments: list[SearchAttachment] | None = None  # kind Document: the uploads of this content (R78)


class SearchOut(BaseModel):
    q: str
    items: list[SearchHit]
