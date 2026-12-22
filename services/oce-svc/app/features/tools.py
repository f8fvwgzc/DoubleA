"""DoubleA tools for agents (R33): one registry for chat runs (client function tools) and Codex (`/mcp`).

First filter here: a run only sees the tools its Cedar rules allow (`rules.tools_allow` / `rules.actions`, sent by
work-svc). The real decision is in work-svc: every call goes there with the run token and Cedar checks it again with
the agent as principal. Results come back only through work-svc (and context-svc for knowledge).
"""

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

lazy from doublea_common.jsonrpc import RpcError

from ..utils import clients, spaces
from . import context_tools, notices, platform_tools, service_tools, web_tools

log = logging.getLogger("oce.tools")
LIMIT_TEXT = "tool call limit reached"
# the harness profiles `agents_propose` may name (proposals.py takes no other, also not one that exists)
HARNESSES = ["chat-safe", "plan-safe", "code-sandboxed"]


class ToolLimit(RuntimeError):
    """The run used up its tool calls (harness `max_tool_calls`) and the model still asks for more.

    A runner raises it to end the turn: `call` already answered the calls over the limit with `limit_error`, so
    the model had one answer to finish with what it has. The run then fails with this text."""

    def __init__(self, max_calls: int):
        super().__init__(f"{LIMIT_TEXT} ({max_calls})")
        self.max_calls = max_calls


@dataclass
class ToolCtx:
    run_id: uuid.UUID
    workspace_id: str
    agent_key: str
    agent_user_id: str
    run_token: str
    kind: str
    trigger: dict
    # What tasks_propose / agents_propose write. It must be the run's own result dict: execute.py gives this same
    # object to RunContext (`result=tool_ctx.result`), and handlers only change it in place, never replace it.
    result: dict = field(default_factory=dict)
    # every call the model made, also refused ones (unknown tool, over the limit, declined by the person)
    calls: int = 0
    max_calls: int = 20
    notices: int = 0  # messages sent with `notify` (R92)
    # R91, runs of a control namespace: asked before every tool (features/authz.tool_guard). A dict refuses the call.
    guard: Callable[[str, dict], Awaitable[dict | None]] | None = None

    @property
    def over_limit(self) -> bool:
        """At least one call was refused because the limit is used up (the model has been told)."""
        return self.calls > self.max_calls


Handler = Callable[[ToolCtx, dict], Awaitable[Any]]


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict
    # ("tool", <cedar tool>) | ("action", <cedar action>) | ("designer", ""): an agent that may design agents
    gate: tuple[str, str]
    handler: Handler

    def openai(self) -> dict:
        """Responses API shape (flat). OpenClaw Enterprise takes chat() instead."""
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }

    def chat(self) -> dict:
        """Chat Completions shape, for OCC `POST /agents/{id}/chat` (runners/oce.py may rename it on the wire)."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }

    def mcp(self) -> dict:
        return {"name": self.name, "description": self.description, "inputSchema": self.parameters}


def obj(required: list[str], **props: dict) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S, INT, ID = {"type": "string"}, {"type": "integer"}, {"type": "string", "description": "uuid"}


async def _issues_get(c: ToolCtx, a: dict) -> Any:
    return await clients.as_agent("issues.get", c.run_token, issue_id=a["issue_id"])


async def _issues_list(c: ToolCtx, a: dict) -> Any:
    return await clients.as_agent("issues.list", c.run_token, **{k: v for k, v in a.items() if v is not None})


async def _issues_comment(c: ToolCtx, a: dict) -> Any:
    return await clients.as_agent(
        "issues.add_agent_comment", c.run_token, issue_id=a["issue_id"], body=a["body"]
    )


async def _artifacts_save(c: ToolCtx, a: dict) -> Any:
    return await clients.as_agent("artifacts.create", c.run_token, run_id=str(c.run_id), **a)


async def _context_issue(c: ToolCtx, a: dict) -> Any:
    pack = await clients.context_pack(c.workspace_id, a["issue_id"], c.agent_user_id)
    return pack or {"note": "no context pack available"}


async def _tasks_propose(c: ToolCtx, a: dict) -> Any:
    """The proposed tasks become the run's result (`result.tasks`); a later call replaces an earlier one."""
    raw = a.get("tasks")
    if not isinstance(raw, list):
        raise RpcError(-32602, "tasks must be a list of {title, description, estimate}")
    tasks = []
    for t in raw[:12]:
        title = str(t.get("title") or "").strip() if isinstance(t, dict) else ""
        if title:
            est, desc = t.get("estimate"), t.get("description")
            tasks.append({"title": title[:500], "description": str(desc) if desc else None,
                          "estimate": est if isinstance(est, int) and not isinstance(est, bool) else None})  # fmt: skip
    c.result["tasks"] = tasks
    return {"ok": True, "proposed": len(tasks), "note": "a person reviews and accepts them"}


async def _agents_propose(c: ToolCtx, a: dict) -> Any:
    from . import proposals  # lazy: avoids a cycle

    p = await proposals.create(c, a)
    c.result.setdefault("agent_proposals", []).append(p["id"])
    return {"ok": True, "proposal_id": p["id"], "note": "a person with agent.manage accepts or rejects it"}


TOOLS: list[ToolSpec] = [
    ToolSpec("issues_get", "Read one issue (title, description, status, priority, estimate).",
             obj(["issue_id"], issue_id=ID), ("tool", "context_read"), _issues_get),
    ToolSpec("issues_list", "List issues in this workspace, newest first. Filter by text, project or status.",
             obj([], query=S, project_id=ID, status=S, limit=INT), ("tool", "context_read"), _issues_list),
    ToolSpec("context_issue", "Knowledge pack for an issue: related issues, people, code files and activity.",
             obj(["issue_id"], issue_id=ID), ("tool", "context_read"), _context_issue),
    ToolSpec("issues_comment", "Post a comment on an issue as yourself (markdown).",
             obj(["issue_id", "body"], issue_id=ID, body=S), ("action", "comment.create"), _issues_comment),
    ToolSpec("artifacts_save", "Save an output (report, patch, file) on an issue. Visible to its team only.",
             obj(["issue_id", "title", "body"], issue_id=ID, title=S, body=S,
                 kind={"type": "string", "enum": ["report", "patch", "code", "log", "file"]}),
             ("action", "artifact.create"), _artifacts_save),
    ToolSpec("tasks_propose", "Propose tasks for the issue. A person reviews and accepts them.",
             obj(["tasks"], tasks={"type": "array", "items": obj(["title"], title=S, description=S, estimate=INT)}),
             ("action", "task.write"), _tasks_propose),
    ToolSpec("agents_propose", "Propose a new agent for this workspace. A person reviews and accepts it; you cannot "
             "create agents yourself.",
             obj(["key", "name", "role"], key=S, name=S, description=S, role=S,
                 goals={"type": "array", "items": S}, do={"type": "array", "items": S},
                 dont={"type": "array", "items": S}, output_format=S, skills={"type": "array", "items": S},
                 harness={"type": "string", "enum": HARNESSES},
                 team_ids={"type": "array", "items": {"type": "string", "description": "team id (uuid): the team_id that issues_get and issues_list return, never a team key"}}),
             ("designer", ""), _agents_propose),
]  # fmt: skip
TOOLS += [ToolSpec(*s) for s in platform_tools.SPECS]  # teams, projects, issues, tasks (R86)
TOOLS += [ToolSpec(*s) for s in context_tools.SPECS]  # knowledge_search, graph_neighbors (R90)
TOOLS += [ToolSpec(*s) for s in web_tools.SPECS]  # web_search on OpenAI's hosted search (R87)
BY_NAME = {t.name: t for t in TOOLS}


def available(rules: dict, can_propose_agents: bool = False) -> list[ToolSpec]:
    """The first filter: only tools whose Cedar gate is in this run's rules.

    The "designer" gate (`agents_propose`, R32): the agent was saved with `can_propose_agents` and Cedar gives it
    `context_read`. Its key and the run's kind do not matter."""
    tools_allow, actions = set(rules.get("tools_allow") or []), set(rules.get("actions") or [])
    out = []
    for t in TOOLS:
        kind, name = t.gate
        ok = (
            (kind == "tool" and name in tools_allow)
            or (kind == "action" and name in actions)
            or (kind == "designer" and bool(can_propose_agents) and "context_read" in tools_allow)
        )
        if ok:
            out.append(t)
    return out


async def for_run(workspace_id: Any, agent: dict, rules: dict) -> list[ToolSpec]:
    """The tools of one run. In a control namespace (R91) the agent's own list decides: web search, `notify`
    (R92) and the namespace's service adapters; DoubleA's workspace tools need a work-svc run token and are never there.
    """
    space = await spaces.get(workspace_id)
    if space is None:
        return available(rules, bool(agent.get("can_propose_agents")))
    patterns = agent.get("tools") or []
    out = [t for t in TOOLS if t.name == "web_search" and spaces.tool_allowed(patterns, t.name)]
    if spaces.tool_allowed(patterns, "notify") and (spec := await notices.tool(space, agent)):
        out.append(spec)
    return out + await service_tools.specs(space, patterns)


def limit_error(max_calls: int) -> dict:
    """What a call over the limit gets. `limit_reached` is the sign for code (`is_limit`); the text is for the
    model."""
    return {"error": f"{LIMIT_TEXT} ({max_calls}): answer now with what you have, do not call more tools",
            "limit_reached": True, "max_tool_calls": max_calls}  # fmt: skip


def is_limit(result: Any) -> bool:
    """True for the tool result of a call that was refused because the limit is used up."""
    return isinstance(result, dict) and result.get("limit_reached") is True


async def call(ctx: ToolCtx, allowed: list[ToolSpec], name: str, args: dict | str | None) -> tuple[bool, Any]:
    """Run one tool call. Unknown or filtered tools and work-svc denials come back as errors, never raise.

    Every call counts against the harness limit, also one to an unknown tool (a model that keeps asking for a
    tool it does not have must reach the limit too). Over the limit nothing runs: the answer is `limit_error`
    and `ctx.over_limit` is true, so the runner can end the turn (`ToolLimit`)."""
    ctx.calls += 1
    if ctx.over_limit:
        return False, limit_error(ctx.max_calls)
    spec = next((t for t in allowed if t.name == name), None)
    if spec is None:
        return False, {"error": f"tool '{name}' is not available to you in this run"}
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except json.JSONDecodeError:
            return False, {"error": "arguments are not valid JSON"}
    if args is not None and not isinstance(args, dict):
        return False, {"error": "arguments must be a JSON object"}
    # outside the try: a Stop while a person is asked ends the run, not just the call
    refused = await ctx.guard(service_tools.public(name), args or {}) if ctx.guard else None
    if refused is not None:
        return False, refused
    try:
        return True, await spec.handler(ctx, args or {})
    except RpcError as e:
        return False, {"error": e.message, "code": e.code}
    except KeyError as e:
        return False, {"error": f"missing argument {e}"}
    except Exception as e:  # noqa: BLE001
        log.warning("tool %s failed: %s", name, e)
        return False, {"error": f"tool failed: {type(e).__name__}"}
