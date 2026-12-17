"""Platform tools (R86): an agent does a member's work in chat: teams, projects, issues, tasks.

tools.py adds these to its registry (one list for chat function tools and Codex `/mcp`). The gate is only the
first filter, from the run's Cedar rules (`rules.actions` / `tools_allow`, work-svc `authz.rules`). The decision is in
work-svc (features/agent_actions.py): every write is checked with Cedar for the agent AND for the person who started
the run. With a chat's "Ask before actions", every tool in WRITES asks the person first (runners/approval.py).

Entries are plain tuples (name, description, JSON schema, gate, handler) so this module does not import tools.py.
"""

from typing import Any

from ..utils import clients
lazy from .tools import ToolCtx


def _obj(required: list[str], **props: dict) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def _null(schema: dict) -> dict:
    """Optional and clearable: null clears the field."""
    return {**schema, "type": [schema["type"], "null"]}


S, INT = {"type": "string"}, {"type": "integer"}
ID = {"type": "string", "description": "uuid"}
DATE = {"type": "string", "description": "YYYY-MM-DD"}
IDS = {"type": "array", "items": ID}
PRIORITY = {
    "type": "integer",
    "minimum": 0,
    "maximum": 4,
    "description": "0 none, 1 urgent, 2 high, 3 medium, 4 low",
}
STATUS = {"type": "string", "enum": ["Backlog", "Ready", "InProgress", "Waiting", "Hold", "Done", "Canceled"]}
PROJECT_STATUS = {
    "type": "string",
    "enum": ["backlog", "planned", "in_progress", "paused", "completed", "canceled"],
}
ESTIMATE = {"type": "integer", "description": "one of the team's estimate_options (teams_get)"}

ISSUE_CHANGES = {"title": S, "description": _null(S), "status": STATUS, "priority": PRIORITY,
                 "estimate": _null(ESTIMATE), "assignee_id": _null(ID), "label_ids": IDS,
                 "iteration_id": _null(ID), "milestone_id": _null(ID), "due_date": _null(DATE),
                 "project_id": {**ID, "description": "uuid of another project of the same team (moves the issue)"}}  # fmt: skip
TASK_CHANGES = {"title": S, "description": _null(S), "status": STATUS, "estimate": _null(ESTIMATE),
                "assignee_id": _null(ID)}  # fmt: skip


def _pick(a: dict, props: dict) -> dict:
    """Only declared arguments go to work-svc; for creates, missing and null are the same."""
    return {k: a[k] for k in props if k in a}


def _call(method: str, id_arg: str | None = None, props: dict | None = None, changes: bool = False):
    """A handler: the work-svc method with the run token. Updates send `changes` (explicit nulls kept)."""

    async def handler(c: ToolCtx, a: dict) -> Any:
        kw = {id_arg: a[id_arg]} if id_arg else {}
        rest = _pick(a, props or {})
        if changes:
            kw["changes"] = rest
        else:
            kw |= {k: v for k, v in rest.items() if v is not None}
        return await clients.as_agent(method, c.run_token, **kw)

    return handler


TEAM_NEW = {"name": S, "key": {"type": "string", "description": "2-10 capital letters or digits, starting with a "
                                "letter, e.g. MOB; issue ids start with it (MOB-1)"},
            "description": S}  # fmt: skip
PROJECT_NEW = {"name": S, "description": S, "status": PROJECT_STATUS, "priority": PRIORITY, "start_date": DATE,
               "target_date": DATE}  # fmt: skip
ISSUE_NEW = {"title": S, "description": S, "priority": PRIORITY, "estimate": ESTIMATE, "assignee_id": ID,
             "iteration_id": ID, "milestone_id": ID, "due_date": DATE, "label_ids": IDS}  # fmt: skip
TASK_NEW = {"title": S, "description": S, "status": STATUS, "estimate": ESTIMATE, "assignee_id": ID}
READ = ("tool", "context_read")

# (name, description, parameters, gate, handler). tasks_create / tasks_update are gated on issue.update: Cedar
# grants it exactly like task.write (both are "work" on the issue), and propose runs drop it (work-svc
# agent_runs.start_run), so a propose run still proposes tasks for a person to accept and never creates them.
SPECS: list[tuple] = [
    ("teams_list", "List the workspace's teams (id, key, name) and whether you are a member. Other tools take the "
     "team id (uuid), never the key.", _obj([]), READ, _call("teams.list")),
    ("teams_get", "One team: its members (ids to assign), labels, open iterations, estimate options and projects. "
     "Call it before creating or changing issues in that team.", _obj(["team_id"], team_id=ID), READ,
     _call("teams.get", "team_id")),
    ("projects_list", "List projects (id, name, team_id, status). Filter by team id or by name.",
     _obj([], team_id=ID, query=S), READ, _call("projects.list", props={"team_id": ID, "query": S})),
    ("tasks_list", "List an issue's tasks (id, identifier like ENG-12.3, title, status).",
     _obj(["issue_id"], issue_id=ID), READ, _call("tasks.list", "issue_id")),
    ("teams_create", "Create a team when the person asks for one. The person you work for owns it; you join it as "
     "a member.", _obj(["name", "key"], **TEAM_NEW), ("action", "team.create"), _call("teams.create", props=TEAM_NEW)),
    ("projects_create", "Create a project in a team you are a member of.", _obj(["team_id", "name"], team_id=ID,
     **PROJECT_NEW), ("action", "project.create"), _call("projects.create", "team_id", PROJECT_NEW)),
    ("issues_create", "Create an issue in a project (it starts in Backlog). Get ids from teams_get and projects_list "
     "first; never invent ids.", _obj(["project_id", "title"], project_id=ID, **ISSUE_NEW),
     ("action", "issue.create"), _call("issues.create", "project_id", ISSUE_NEW)),
    ("issues_update", "Change an issue: only the fields you pass change; null clears one. label_ids replaces all "
     "labels. project_id moves it to another project of the same team. To drop an issue set status Canceled; you "
     "cannot delete.", _obj(["issue_id"], issue_id=ID, **ISSUE_CHANGES), ("action", "issue.update"),
     _call("issues.update", "issue_id", ISSUE_CHANGES, changes=True)),
    ("tasks_create", "Add a task to an issue.", _obj(["issue_id", "title"], issue_id=ID, **TASK_NEW),
     ("action", "issue.update"), _call("tasks.create", "issue_id", TASK_NEW)),
    ("tasks_update", "Change a task: only the fields you pass change; null clears one.",
     _obj(["task_id"], task_id=ID, **TASK_CHANGES), ("action", "issue.update"),
     _call("tasks.update", "task_id", TASK_CHANGES, changes=True)),
]  # fmt: skip
WRITES = frozenset({"teams_create", "projects_create", "issues_create", "issues_update", "tasks_create",
                    "tasks_update"})  # fmt: skip


def _q(v: Any, n: int = 120) -> str:
    return f"“{str(v or '')[:n]}”"


def _fields(args: dict, skip: str) -> str:
    parts = [f"{k} → {'none' if v is None else v}" for k, v in args.items() if k != skip][:6]
    return ", ".join(str(p)[:80] for p in parts) or "nothing"


def summary(tool: str, args: dict) -> str:
    """One line a person can decide on (the approval card)."""
    if tool == "teams_create":
        return f"Create the team {_q(args.get('name'))} ({args.get('key')}); you will own it"
    if tool == "projects_create":
        return f"Create the project {_q(args.get('name'))}"
    if tool == "issues_create":
        return f"Create the issue {_q(args.get('title'))}"
    if tool == "issues_update":
        return f"Change the issue: {_fields(args, 'issue_id')}"
    if tool == "tasks_create":
        return f"Add the task {_q(args.get('title'))} to the issue"
    if tool == "tasks_update":
        return f"Change the task: {_fields(args, 'task_id')}"
    return f"Run {tool}"
