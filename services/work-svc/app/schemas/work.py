"""Issues, tasks, comments, attachments, views, relations."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from ..models import RelationType, Status
from .org import LabelOut
from .session import ORM


class IssueCreate(BaseModel):
    """No status: every issue starts in Backlog (R85). A `status` sent by an older client is ignored."""

    project_id: uuid.UUID
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    priority: int = Field(default=0, ge=0, le=4)
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    iteration_id: uuid.UUID | None = None
    due_date: date | None = None
    label_ids: list[uuid.UUID] = []


class IssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    status: Status | None = None
    priority: int | None = Field(default=None, ge=0, le=4)
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    iteration_id: uuid.UUID | None = None
    due_date: date | None = None
    sort_order: float | None = None
    label_ids: list[uuid.UUID] | None = None


class IssueOut(ORM):
    id: uuid.UUID
    team_id: uuid.UUID
    project_id: uuid.UUID
    milestone_id: uuid.UUID | None
    iteration_id: uuid.UUID | None
    number: int
    identifier: str
    title: str
    description: str | None
    status: Status
    priority: int
    estimate: int | None
    assignee_id: uuid.UUID | None
    creator_id: uuid.UUID
    due_date: date | None
    sort_order: float
    completed_at: datetime | None
    canceled_at: datetime | None = None  # R85: the Retrospective dates cancellations
    created_at: datetime
    updated_at: datetime
    labels: list[LabelOut] = []
    task_count: int = 0
    task_done: int = 0


class IssueFilter(BaseModel):
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    iteration_id: uuid.UUID | None = None
    status: list[Status] = []
    priority: list[int] = []
    assignee_ids: list[uuid.UUID] = []
    label_ids: list[uuid.UUID] = []
    q: str | None = None


class RelationIn(BaseModel):
    related_issue_id: uuid.UUID
    type: RelationType = RelationType.related


class RelationOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    related_issue_id: uuid.UUID
    type: RelationType


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    status: Status = Status.backlog
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    sort_order: float = 0


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = None
    status: Status | None = None
    estimate: int | None = None
    assignee_id: uuid.UUID | None = None
    sort_order: float | None = None


class TaskOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    number: int
    identifier: str  # ENG-12.3: the public id (R79)
    title: str
    description: str | None
    status: Status
    estimate: int | None
    assignee_id: uuid.UUID | None
    sort_order: float
    source: str
    agent_id: uuid.UUID | None
    created_at: datetime


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=20000)
    parent_id: uuid.UUID | None = None


class CommentOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    parent_id: uuid.UUID | None
    author_id: uuid.UUID | None
    body: str
    created_at: datetime


class AttachmentOut(ORM):
    id: uuid.UUID
    issue_id: uuid.UUID
    task_id: uuid.UUID | None = None
    filename: str
    path: str | None = None  # folder upload: path inside the folder
    content_type: str
    size: int
    sha256: str | None = None  # of the bytes (R78); None for uploads from before
    created_at: datetime
    deduplicated: bool = False  # this upload matched an existing attachment: nothing was added


class ViewIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    filters: IssueFilter = IssueFilter()
    layout: Literal["list", "board"] = "list"
    group_by: Literal["status", "priority", "assignee", "project", "milestone", "none"] = "status"
    order_by: Literal["priority", "updated", "created", "estimate", "due_date"] = "priority"
    shared: bool = False


class ViewOut(ORM):
    id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    description: str | None
    team_id: uuid.UUID | None
    project_id: uuid.UUID | None
    filters: dict
    layout: str
    group_by: str
    order_by: str
    shared: bool
