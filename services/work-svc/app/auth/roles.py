"""Role -> permission map. The active role is chosen at login (role picker)."""
from ..models import Role

# Higher number = more power. Used to sort the role picker.
RANK = {
    Role.platform_admin: 100,
    Role.workspace_owner: 80,
    Role.workspace_admin: 60,
    Role.member: 40,
    Role.guest: 10,
}

READ = "read"
COMMENT = "comment"
ISSUE_WRITE = "issue:write"
PROJECT_WRITE = "project:write"
TEAM_MANAGE = "team:manage"
MEMBERS_MANAGE = "members:manage"
WORKSPACE_MANAGE = "workspace:manage"
AGENT_USE = "agent:use"
AGENT_MANAGE = "agent:manage"
PLATFORM_MANAGE = "platform:manage"

PERMISSIONS: dict[Role, set[str]] = {
    Role.guest: {READ, COMMENT},
    Role.member: {READ, COMMENT, ISSUE_WRITE, PROJECT_WRITE, AGENT_USE},
    Role.workspace_admin: {READ, COMMENT, ISSUE_WRITE, PROJECT_WRITE, TEAM_MANAGE, MEMBERS_MANAGE, AGENT_USE, AGENT_MANAGE},
    Role.workspace_owner: {
        READ, COMMENT, ISSUE_WRITE, PROJECT_WRITE, TEAM_MANAGE, MEMBERS_MANAGE,
        WORKSPACE_MANAGE, AGENT_USE, AGENT_MANAGE,
    },
}
# Platform admin can do everything, in every workspace.
PERMISSIONS[Role.platform_admin] = set().union(*PERMISSIONS.values()) | {PLATFORM_MANAGE}


def has(role: Role, perm: str) -> bool:
    return perm in PERMISSIONS.get(role, set())
