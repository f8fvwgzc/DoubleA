"""Notifications, favorites, realtime sync events, agentic payloads, artifacts."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from ..models import Role, Visibility
from .session import ORM, UserOut


class NotificationOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    type: str
    actor_user_id: uuid.UUID | None
    issue_id: uuid.UUID | None
    project_id: uuid.UUID | None
    title: str
    body: str | None
    read_at: datetime | None
    created_at: datetime


class FavoriteIn(BaseModel):
    target_type: Literal["issue", "project", "view", "team", "iteration"]
    target_id: uuid.UUID


class FavoriteOut(ORM):
    id: uuid.UUID
    target_type: str
    target_id: uuid.UUID
    sort_order: float


class SyncEvent(BaseModel):
    """One activity_log row as the realtime stream and /sync send it."""

    type: Literal["sync"] = "sync"
    sync_id: int
    entity: str
    id: uuid.UUID
    action: str
    changes: dict[str, Any] = {}
    data: dict[str, Any] | None = None


class SyncPage(BaseModel):
    events: list[SyncEvent]
    last_sync_id: int
    reset: bool = False  # gap too large: refetch everything


class ArtifactOut(ORM):
    id: uuid.UUID
    team_id: uuid.UUID
    project_id: uuid.UUID
    issue_id: uuid.UUID | None
    task_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    kind: str
    title: str
    content_type: str
    size: int
    visibility: Visibility
    created_at: datetime


class TaskProposal(BaseModel):
    title: str
    description: str | None = None
    estimate: int | None = None


class AcceptProposalsIn(BaseModel):
    agent_key: str | None = None
    tasks: list[TaskProposal]


class ProposeOut(BaseModel):
    agent_key: str
    tasks: list[TaskProposal]


class AgentIn(BaseModel):
    """Create or update an agent (R23): its oce-svc registry fields, plus teams it joins as a member."""

    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,79}$")
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    instructions: str = ""  # plain role text; or `profile` (role, goals, do, dont, output_format, examples)
    profile: dict | None = None
    harness_key: str = Field(default="chat-safe", pattern=r"^[a-z][a-z0-9-]{1,79}$")
    skills: list[str] = []
    team_ids: list[uuid.UUID] = []
    # R90: the agent's own model and effort in OpenClaw Enterprise. null (or "") = the workspace default; a field
    # that is not sent keeps the stored value. oce-svc refuses a model the admin has not enabled (400).
    model: str | None = Field(default=None, max_length=120)
    effort: str | None = Field(default=None, max_length=20)
    # "May design new agents" (R32). Only workspace admins (Cedar agent.manage) may send a value: 403 for others.
    # null or not sent = keep the stored value (false for a new agent).
    can_propose_agents: bool | None = None
    # true = "+ New agent": 409 when an agent of this workspace already has the key (active or disabled), so a
    # create never overwrites one. null, false or not sent = create or edit, as before.
    create: bool | None = None

    @field_validator("model", "effort", mode="before")
    @classmethod
    def _blank_is_default(cls, v: Any) -> Any:
        """A form's empty choice ("Workspace default") means null."""
        return None if isinstance(v, str) and not v.strip() else v


class AgentOce(BaseModel):
    """Where the agent stands in OpenClaw Enterprise right after a save (R90), as oce-svc reports it."""

    state: str = "absent"  # absent | stopped | deploying | running | failed
    synced: bool = False  # false: saved in DoubleA; OpenClaw Enterprise is updated when it is back
    reason: str | None = None


class AgentOut(BaseModel):
    """An agent is a user row (kind = agent) with a workspace role and team memberships."""

    user: UserOut
    role: Role
    team_ids: list[uuid.UUID]
    can_edit: bool = (
        False  # for the caller: PUT /agents would be allowed (admins; team owners: agents they made)
    )
    can_disable: bool = False  # DELETE /agents/{key} would be allowed
    oce: AgentOce | None = None  # only in the answer of a save (PUT /agents, accept a proposal); else null


class AgentDetailOut(AgentOut):
    """One agent with its oce-svc registry fields, so an edit form can prefill everything it saves back."""

    description: str = ""
    harness_key: str = "chat-safe"
    skills: list[str] = []
    profile: dict | None = None
    prompt_version: int = 0
    status: str = "active"
    model: str | None = None  # null = the workspace default
    effort: str | None = None  # null = the model's default effort
    can_propose_agents: bool = False  # "May design new agents" (R32)


class DesignerOut(BaseModel):
    """The agent that designs new agents when a person clicks "Ask" (R32, R90)."""

    agent_key: str


class EnhanceIn(BaseModel):
    """A rough description for the prompt enhancer (R36). `key` compares with that agent's current prompt."""

    description: str = Field(min_length=3, max_length=4000)
    name: str | None = Field(default=None, max_length=200)
    key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,79}$")


class AgentRules(BaseModel):
    """What Cedar allows this agent (R24). oce-svc applies tools_allow / tools_deny to its runs."""

    principal: str
    scope: dict
    tools_allow: list[str]
    tools_deny: list[str]
    actions: list[str]
