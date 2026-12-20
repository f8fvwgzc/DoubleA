"""The `/mcp` tool bridge for Codex runs (R35, specs/agent-runs.md §3).

Codex in the sandbox connects here (MCP streamable HTTP, JSON responses) with a random per-run bridge key
(`Authorization: Bearer <key>`, env DOUBLEA_MCP_KEY). The key maps to one run in Redis (`oce:mcp:<key>`) and dies
with the run. The work-svc run token never enters the sandbox: tool handlers use it here, and work-svc checks Cedar
on every call. `tools/list` shows only the tools this run's rules allow (features/tools.py `available`); a write in
`approval.ASK_FIRST` waits for the person first when the run asks before actions (R82, R86).
"""

import json
import logging
import uuid
from collections import Counter
from typing import Any

from doublea_common import non_agentic
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic_core import from_json

from ..db import Session
from ..models import Agent, HarnessProfile, Run
from ..runners import approval
from ..runners.base import Stopped
from ..utils import body, spaces
from ..utils.redis import k, redis
from . import tools as tool_bridge
from .execute import LIVE
from .model_proxy import crowded

log = logging.getLogger("oce.mcp")
router = APIRouter()
SERVER = {"name": "doublea", "version": "0.2.0"}
PROTOCOL = "2025-06-18"
MAX_BODY = 4 * 1024 * 1024  # the agent's own commands can call this too
MAX_VALUES = 50_000  # in one body: the arguments stay here while a person decides or a service works
MAX_CALLS = 8  # of one run at once; Codex makes a few, its commands could make thousands
MAX_BATCH = 50  # each small `tools/list` in it gets the whole list as its answer


BUSY: Counter[str] = Counter()  # run id → its calls that are here now


def _err(mid: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


async def _context(run_id: str) -> tuple[tool_bridge.ToolCtx, list[tool_bridge.ToolSpec]] | None:
    """The live run's tool context, or (another instance runs it) one rebuilt from Postgres + Redis."""
    if (ctx := LIVE.get(run_id)) is not None:
        return ctx.tool_ctx, ctx.tools
    token = await redis().hget(k("run", run_id, "secrets"), "run_token")
    async with Session() as db:
        run = await db.get(Run, uuid.UUID(run_id))
        managed = run is not None and await spaces.get(run.workspace_id) is not None
        # a control namespace's run (R91) may need a person's answer, which only its own instance can wait for
        if run is None or run.status not in ("running", "waiting") or not token or managed:
            return None
        agent = await db.get(Agent, run.agent_key)
        harness = await db.get(HarnessProfile, run.harness_key)
    calls = await redis().incr(k("run", run_id, "mcp_calls"))
    tctx = tool_bridge.ToolCtx(run.id, str(run.workspace_id), run.agent_key, str(run.agent_user_id), token, run.kind,
                               run.trigger, calls=calls - 1, max_calls=harness.max_tool_calls if harness else 20)  # fmt: skip
    return tctx, tool_bridge.available(run.rules, bool(agent and agent.can_propose_agents))


async def _ask_first(run_id: str, name: str, args: Any) -> dict | None:
    """A chat with "Ask before actions" asks the person before a write here too (R82, R86). None: go ahead."""
    if name not in approval.ASK_FIRST:
        return None
    # Another instance runs it: only that one can ask, so refuse while asking is on.
    if (ctx := LIVE.get(run_id)) is None:
        async with Session() as db:
            run = await db.get(Run, uuid.UUID(run_id))
        ask = run is not None and (run.input or {}).get("approval") == "ask"
        return {"error": "this action needs the person's approval; try again"} if ask else None
    decision = await approval.gate(ctx, name, args)
    if decision is None or decision in approval.ACCEPT:
        return None
    return {"error": "the person did not approve this action", "decision": decision}


async def _one(msg: dict, run_id: str) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method", ""), msg.get("params") or {}
    if mid is None:  # notification (notifications/initialized, cancelled, …)
        return None
    if method == "initialize":
        version = params.get("protocolVersion") or PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": version, "serverInfo": SERVER,
                                                        "capabilities": {"tools": {"listChanged": False}}}}  # fmt: skip
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    got = await _context(run_id)
    if got is None:
        return _err(mid, -32003, "this run is no longer active")
    tctx, allowed = got
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [t.mcp() for t in allowed]}}
    if method == "tools/call":
        name = str(params.get("name", ""))
        args = params.get("arguments")
        try:
            refused = await _ask_first(run_id, name, args)
            ok, out = (False, refused) if refused else await tool_bridge.call(tctx, allowed, name, args)
        except Stopped:  # the run ends now; Codex still gets an answer to this call
            ok, out = False, {"error": "the run was stopped"}
        text = json.dumps(out, default=str)
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"content": [{"type": "text", "text": text}], "isError": not ok},
        }
    return _err(mid, -32601, f"method not found: {method}")


@router.post("/mcp")
async def mcp(request: Request) -> Response:
    if non_agentic():
        return JSONResponse({"detail": "agentic features are disabled (NON_AGENTIC=TRUE)"}, status_code=403)
    auth = request.headers.get("authorization", "")
    key = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    run_id = await redis().get(k("mcp", key)) if key else None
    if not run_id:
        return JSONResponse({"detail": "unknown or expired run key"}, status_code=401)
    if BUSY[run_id] >= MAX_CALLS:
        return JSONResponse({"detail": f"this run has {MAX_CALLS} calls open already"}, status_code=429)
    BUSY[run_id] += 1
    try:
        return await _answer(request, run_id)
    finally:
        BUSY[run_id] -= 1
        if not BUSY[run_id]:
            del BUSY[run_id]


async def _answer(request: Request, run_id: str) -> Response:
    raw = await body.read(request, MAX_BODY)
    if raw is None:
        return JSONResponse({"detail": "the request is larger than 4 MB"}, status_code=413)
    if crowded(raw, MAX_VALUES):
        return JSONResponse({"detail": f"the request has more than {MAX_VALUES} values"}, status_code=413)
    try:
        msg = from_json(raw)
    except ValueError:
        return JSONResponse(_err(None, -32700, "Parse error"), status_code=400)
    if isinstance(msg, list) and len(msg) > MAX_BATCH:
        return JSONResponse(_err(None, -32600, f"more than {MAX_BATCH} messages"), status_code=400)
    if isinstance(msg, list):
        out = [r for r in [await _one(m, run_id) for m in msg if isinstance(m, dict)] if r is not None]
        return JSONResponse(out) if out else Response(status_code=202)
    if not isinstance(msg, dict):
        return JSONResponse(_err(None, -32600, "Invalid Request"), status_code=400)
    res = await _one(msg, run_id)
    return JSONResponse(res) if res is not None else Response(status_code=202)


@router.get("/mcp")
async def mcp_get() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})  # no server-initiated stream


@router.delete("/mcp")
async def mcp_delete() -> Response:
    return Response(status_code=204)
