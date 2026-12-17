"""Agent chat page (R82): chats, the /chat request, chat attachments, models, skills, voice."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .repos import Effort, ModelChoice

_KEY = r"^[a-z][a-z0-9-]{1,79}$"  # agent and skill keys (oce-svc registry)
ChatApproval = Literal["ask", "auto"]


class ChatScope(BaseModel):
    """What the chat is about, under the workspace. Each id must be visible to the caller (else 404)."""

    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    iteration_id: uuid.UUID | None = None  # R84: iterations, never "cycles"


class ChatIn(BaseModel):
    """One chat turn. No `chat_id` and no `conversation_id`: the server creates a chat. `conversation_id` (the old
    chat sidebar) keeps the old unsaved behaviour for now. Settings given here are saved on the chat.
    No `agent_key`: a new chat gets the workspace's first agent that can chat (R89; 409 when there is none), an
    existing chat keeps its agent."""

    message: str = Field(min_length=1, max_length=20000)
    agent_key: str | None = Field(default=None, pattern=_KEY)
    chat_id: uuid.UUID | None = None
    conversation_id: str | None = Field(default=None, min_length=1, max_length=80)  # deprecated
    issue_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=120)
    effort: Effort | None = None
    skills: list[str] | None = Field(default=None, max_length=20)
    approval: ChatApproval | None = None  # None: the chat's saved mode ("ask" for a new chat)
    scope: ChatScope | None = None
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


class ChatRef(BaseModel):
    """`chat` in the `started` frame of POST /chat."""

    id: uuid.UUID
    number: int
    title: str


class ChatIssueRef(BaseModel):
    identifier: str
    title: str


class ChatProjectRef(BaseModel):
    id: uuid.UUID
    slug: str  # the project's public id (R79 `slug_id`)
    name: str


class AgentChatOut(BaseModel):
    id: uuid.UUID
    number: int
    title: str
    agent_key: str
    pinned: bool
    pin_order: int | None
    issue: ChatIssueRef | None = None
    task: ChatIssueRef | None = None
    project: ChatProjectRef | None = None  # from the issue, else from the scope
    scope: ChatScope
    model: str | None
    effort: str | None
    skills: list[str]
    approval: ChatApproval
    last_run_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ChatAttachmentRef(BaseModel):
    id: uuid.UUID
    name: str


class AgentChatMessageOut(BaseModel):
    id: uuid.UUID
    role: Literal["user", "agent", "error"]
    text: str
    run_id: uuid.UUID | None = None
    attachments: list[ChatAttachmentRef] = []
    created_at: datetime


class AgentChatDetailOut(AgentChatOut):
    messages: list[AgentChatMessageOut]  # oldest first


class AgentChatPatch(BaseModel):
    """Only the fields sent change. `title` set by hand stops the automatic title."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    pinned: bool | None = None
    agent_key: str | None = Field(default=None, pattern=_KEY)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    effort: Effort | None = None
    skills: list[str] | None = Field(default=None, max_length=20)
    approval: ChatApproval | None = None
    scope: ChatScope | None = None


class ChatPinsIn(BaseModel):
    """The full pin order after a drag and drop: these chats are pinned in this order, all others are not."""

    ids: list[uuid.UUID] = Field(max_length=200)


class ChatAttachmentOut(BaseModel):
    id: uuid.UUID
    name: str
    size: int
    content_type: str


class AgentModelsOut(BaseModel):
    """The workspace's enabled models (R59), for the composer. Nothing secret."""

    models: list[ModelChoice]
    default_model: str | None


class SkillIn(BaseModel):
    key: str = Field(pattern=_KEY)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    body: str = Field(default="", max_length=50_000)  # SKILL.md body


class SkillOut(BaseModel):
    key: str
    name: str
    description: str
    body: str
    version: int
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TranscriptOut(BaseModel):
    text: str


class RealtimeIn(BaseModel):
    agent_key: str = Field(pattern=_KEY)
    chat_id: uuid.UUID | None = None


class RealtimeSessionOut(BaseModel):
    """An ephemeral OpenAI Realtime key for one WebRTC call: the browser posts its SDP offer to `calls_url`."""

    client_secret: str
    expires_at: int  # unix seconds
    model: str
    calls_url: str  # {workspace base_url}/realtime/calls, e.g. https://api.openai.com/v1/realtime/calls
