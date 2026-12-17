"""All 24 tables (specs/data-model.md). Importing this package registers them on Base.metadata."""

from .agent_chats import AgentChat, AgentChatAttachment, AgentChatMessage
from .base import (
    ESTIMATE_SCALES,
    PRIORITIES,
    SCHEMA,
    EstimateType,
    IterationRollover,
    ProjectHealth,
    ProjectRole,
    ProjectStatus,
    RelationType,
    Role,
    Status,
    TeamRole,
    UserKind,
    Visibility,
)
from .org import Team, TeamMember, User, Workspace, WorkspaceMember
from .people import Favorite, Notification, View, issue_subscriptions
from .planning import Iteration, Milestone, Project, ProjectMember
from .platform import ActivityLog, Artifact
from .repos import RepoProvider, Repository, RepoStatus, SecretKind, WorkspaceSecret
from .work import Attachment, Comment, Issue, IssueRelation, Label, Task, issue_labels

__all__ = [
    "ESTIMATE_SCALES", "PRIORITIES", "SCHEMA", "ActivityLog", "AgentChat", "AgentChatAttachment", "AgentChatMessage",
    "Artifact", "Attachment",
    "Comment", "EstimateType", "Favorite", "Issue", "IssueRelation", "Iteration", "IterationRollover", "Label", "Milestone",
    "Notification", "Project", "ProjectHealth", "ProjectMember", "ProjectRole", "ProjectStatus",
    "RelationType", "RepoProvider", "RepoStatus", "Repository", "Role", "SecretKind", "Status", "Task", "Team", "TeamMember", "TeamRole", "User", "UserKind", "View",
    "Visibility", "Workspace", "WorkspaceMember", "WorkspaceSecret", "issue_labels", "issue_subscriptions",
]  # fmt: skip
