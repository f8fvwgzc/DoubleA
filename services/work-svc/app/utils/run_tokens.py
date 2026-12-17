"""Agent run tokens (R33, specs/agent-runs.md): who an agent run acts as, checked on every tool call.

work-svc mints one per run (`POST /api/v1/agentic/runs`) and hands it to oce-svc, which keeps it in memory and
Redis only; it never enters a prompt, an event or the Codex sandbox. Claims: typ=agent_run, sub=agent user id,
ws, run, by (the person who started the run; R86 checks Cedar for them too), and optionally project and issue. Every agent RPC turns it back into a Cedar principal (the agent) and
asks Cedar for the action on the resource, so the token proves identity, never permission.
"""

import uuid
from dataclasses import dataclass

lazy import jwt
lazy from doublea_common.jsonrpc import FORBIDDEN, RpcError

from ..config import settings
from ..middleware import tokens

TYP = "agent_run"
MINUTES = {"code": 60}  # code runs may take 30 min + queue time; everything else 30 min
DEFAULT_MINUTES = 30


@dataclass(frozen=True)
class RunClaims:
    agent_id: uuid.UUID
    workspace_id: uuid.UUID
    run_id: uuid.UUID
    project_id: uuid.UUID | None = None
    issue_id: uuid.UUID | None = None
    by: uuid.UUID | None = None  # the person who started the run (R86)


def mint(c: RunClaims, kind: str = "chat") -> str:
    claims = {"sub": str(c.agent_id), "typ": TYP, "ws": str(c.workspace_id), "run": str(c.run_id),
              "project": str(c.project_id) if c.project_id else None,
              "issue": str(c.issue_id) if c.issue_id else None, "by": str(c.by) if c.by else None}  # fmt: skip
    token, _, _ = tokens._encode(claims, MINUTES.get(kind, DEFAULT_MINUTES))
    return token


def verify(token: str) -> RunClaims:
    """The run's claims, or JSON-RPC -32003. Refuses everything when NON_AGENTIC=TRUE (R39)."""
    if settings().non_agentic:
        raise RpcError(FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")
    try:
        d = tokens.decode(token or "", TYP)
        project, issue, by = (uuid.UUID(d[k]) if d.get(k) else None for k in ("project", "issue", "by"))
        return RunClaims(uuid.UUID(d["sub"]), uuid.UUID(d["ws"]), uuid.UUID(d["run"]), project, issue, by)
    except (jwt.InvalidTokenError, KeyError, ValueError) as e:
        raise RpcError(FORBIDDEN, "invalid or expired run token") from e
