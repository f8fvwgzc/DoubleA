"""Knowledge tools for agents (R90): search the workspace's knowledge and walk its graph, through context-svc.

OpenClaw Enterprise has no knowledge or retrieval service of its own, so RAG and the graph stay in context-svc.
Both tools sit behind the Cedar tool `context_read` (the first filter, tools.py `available`). context-svc asks Cedar
again with the agent as principal (its `guard`, the same as for `context.issue`). The workspace and the agent id come
from the run, never from the model's arguments.

Known limit, like `context_issue`: the Cedar check is on the workspace, not on each team. An agent on one team can
find text of another team in the same workspace.

A result is at most MAX_CHARS characters as JSON: what does not fit is left out and the result says so in `cut`.
A context-svc failure is a short tool error the model can read; it never ends the run.

Entries are plain tuples (name, description, JSON schema, gate, handler), like platform_tools.py.
"""

import json
import logging
import re
from typing import Any

lazy from doublea_common.jsonrpc import FORBIDDEN, INVALID_PARAMS, METHOD_NOT_FOUND, RpcError

from ..utils import clients
lazy from .tools import ToolCtx

log = logging.getLogger("oce.context")

MAX_CHARS = 12_000  # one tool result, as the JSON text the model gets
MAX_TEXT = 2_000  # one text field of one result
MAX_QUERY = 1_000
SEARCH_LIMIT = 10
NEIGHBOR_LIMIT = 50
CUT = "(cut)"
UNAVAILABLE = -32013  # the same code as "OpenClaw Enterprise is not reachable"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")  # a node type of the graph, e.g. Issue
DEBUG_KEYS = ("legs",)  # search.query's own bookkeeping per hit: of no use to the model


def _int(raw: Any, default: int, top: int) -> int:
    """A whole number from 1 to `top`; anything else (missing, text, true) is the default."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return default
    try:
        return max(1, min(int(raw), top))
    except ValueError, OverflowError:
        return default


def _kinds(raw: Any) -> list[str]:
    """Node type names only (one name or a list); the rest is dropped."""
    out = []
    for kind in [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []:
        kind = kind.strip() if isinstance(kind, str) else ""
        if NAME.fullmatch(kind) and kind not in out:
            out.append(kind)
    return out[:10]


def _trim(value: Any, depth: int = 0) -> Any:
    """Smaller, same meaning: no empty fields, long texts cut (with the marker), search's own `legs` left out."""
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else f"{value[:MAX_TEXT]} … {CUT}"
    if depth >= 6:
        return str(value)[:200] if isinstance(value, (dict, list)) else value
    if isinstance(value, dict):
        skip = DEBUG_KEYS if depth == 0 else ()
        return {k: _trim(v, depth + 1) for k, v in value.items() if v is not None and k not in skip}
    if isinstance(value, list):
        return [_trim(v, depth + 1) for v in value]
    return value


def _size(value: Any) -> int:
    return len(json.dumps(value, default=str))  # how the runners and /mcp write a tool result


def fit(key: str, rows: list, limit: int = MAX_CHARS) -> dict:
    """`{key: rows, "count": n}` in at most `limit` characters of JSON. Rows that do not fit are left out from
    the end (the best results come first) and `cut` says how many are shown."""
    rows = [_trim(r) for r in rows]
    out = {key: rows, "count": len(rows)}
    if _size(out) <= limit:
        return out
    kept = list(rows)
    while kept:
        kept.pop()
        note = (f"{CUT} showing {len(kept)} of {len(rows)} results: the rest did not fit in {limit} characters. "
                "Ask for less: a smaller limit or a narrower question")  # fmt: skip
        out = {key: kept, "count": len(kept), "cut": note}
        if kept and _size(out) <= limit:
            return out
    # the first result alone is too large: give its beginning as text
    text, n = json.dumps(rows[0], default=str), limit
    note = f"{CUT} the first of {len(rows)} results is larger than {limit} characters: only its beginning is shown"
    while True:
        out = {key: [], "count": 0, "cut": note, "text": f"{text[:n]} … {CUT}"}
        if _size(out) <= limit or n == 0:
            return out
        n = max(0, min(n - 200, n * 3 // 4))


async def _ask(c: ToolCtx, method: str, what: str, **params: Any) -> Any:
    """One context-svc call for the run's agent. Every failure becomes a short RpcError the model can read
    (tools.py `call` turns it into a tool error)."""
    try:
        return await clients.context().call(
            method, {"workspace_id": c.workspace_id, **params, "agent_id": c.agent_user_id}
        )
    except RpcError as e:
        if e.code == METHOD_NOT_FOUND:  # an older context-svc without this method
            msg = f"{what} is not available: the knowledge service does not have it yet. Go on without it"
        elif e.code == FORBIDDEN:
            msg = f"{what} is not allowed: {str(e.message)[:300]}"
        else:
            msg = f"{what} failed: {str(e.message)[:300]}"
        raise RpcError(e.code, msg) from None
    except Exception as e:  # noqa: BLE001  (context-svc down, timeout, bad answer)
        log.warning("%s: context-svc did not answer: %s", method, type(e).__name__)
        raise RpcError(UNAVAILABLE, f"{what} is not reachable right now. Go on without it") from None


def _rows(got: Any, key: str | None = None) -> list:
    rows = got.get(key) if key and isinstance(got, dict) else got
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


async def _knowledge_search(c: ToolCtx, a: dict) -> Any:
    query = str(a.get("query") or "").strip()[:MAX_QUERY]
    if not query:
        raise RpcError(INVALID_PARAMS, "query is empty: say what to look for")
    limit = _int(a.get("limit"), SEARCH_LIMIT, SEARCH_LIMIT)
    params: dict = {"q": query, "limit": limit}
    if kinds := _kinds(a.get("kinds")):
        params["kinds"] = kinds
    got = await _ask(c, "context.search", "knowledge search", **params)
    return fit("items", _rows(got, "items")[:limit])


async def _graph_neighbors(c: ToolCtx, a: dict) -> Any:
    label, node_id = str(a.get("label") or "").strip(), str(a.get("id") or "").strip()[:200]
    if not NAME.fullmatch(label):
        raise RpcError(INVALID_PARAMS, "label must be one node type, for example Issue, Project or File")
    if not node_id:
        raise RpcError(INVALID_PARAMS, "id is empty: pass the id of the node")
    limit = _int(a.get("limit"), NEIGHBOR_LIMIT, NEIGHBOR_LIMIT)
    got = await _ask(c, "context.neighbors", "graph neighbors", label=label, id=node_id, limit=limit)
    return fit("neighbors", _rows(got)[:limit])


S = {"type": "string"}
READ = ("tool", "context_read")

SPECS: list[tuple] = [
    ("knowledge_search", "Search this workspace's knowledge by meaning and by words: issues, tasks, comments, "
     "projects, uploaded documents, code files and symbols, decisions and learnings. Returns the best matches first "
     "(kind, id, title, a short text). Use it before you answer from memory.",
     {"type": "object",
      "properties": {
          "query": {"type": "string", "description": "what to find, as a full question or a few key words"},
          "kinds": {"type": "array", "items": S, "description": "only these kinds, for example Issue, Task, "
                    "Comment, Project, Document, File, Function, Class, Decision"},
          "limit": {"type": "integer", "minimum": 1, "maximum": SEARCH_LIMIT,
                    "description": f"how many results, 1 to {SEARCH_LIMIT} (default {SEARCH_LIMIT})"}},
      "required": ["query"], "additionalProperties": False},
     READ, _knowledge_search),
    ("graph_neighbors", "What is linked to one thing in the knowledge graph: for an issue its team, project, "
     "people, comments, tasks and code files; for a file its symbols and the issues that name it. Returns each "
     "link (rel, direction) and the linked node (label, id, name or title). Take label and id from "
     "knowledge_search or another tool; never invent ids.",
     {"type": "object",
      "properties": {
          "label": {"type": "string", "description": "the node type, for example Issue, Task, Project, Team, "
                    "User, Document, File, Function, Class, Decision"},
          "id": {"type": "string", "description": "the node's id"},
          "limit": {"type": "integer", "minimum": 1, "maximum": NEIGHBOR_LIMIT,
                    "description": f"how many links, 1 to {NEIGHBOR_LIMIT} (default {NEIGHBOR_LIMIT})"}},
      "required": ["label", "id"], "additionalProperties": False},
     READ, _graph_neighbors),
]  # fmt: skip
