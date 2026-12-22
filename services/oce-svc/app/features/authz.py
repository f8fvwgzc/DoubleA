"""The authz-svc adapter (R91, docs/OCE-API.md#authz-svc): an external service decides what agents may do.

oce-svc POSTs an AuthZEN access evaluation `{subject, action, resource, context}` to the namespace's authz-svc (else
the installation's, AUTHZ_URL) and reads `decision`: true / "allow", false / "deny". A person decides when it is false
with `context.ask: true` (AuthZEN knows only a boolean), or "ask". No authz-svc configured → the agent's own tool list
is the only rule. No usable answer → `on_error`: deny (default) or ask. Every answer goes to the audit log.

Asked for: `run.start` and `task_group.create` (subject: the API client), `tool.call`, and `codex.command` /
`codex.file_change` when the sandbox asks for approval (subject: the agent).
"""

import hashlib
import json
import logging
import re
import shlex
import uuid
from dataclasses import dataclass
from typing import Any

from ..config import settings
from ..models import Space
from ..utils import audit, crypto, egress, spaces
from ..utils.redact import Redactor

log = logging.getLogger("oce.authz")
ACTIONS = ("run.start", "task_group.create", "tool.call", "codex.command", "codex.file_change")
WORDS = {True: "allow", False: "deny", "allow": "allow", "deny": "deny", "ask": "ask"}
MAX_CONTEXT = 20_000


@dataclass(frozen=True)
class Decision:
    decision: str  # allow | deny | ask
    reason: str = ""
    source: str = "none"  # namespace | installation | none
    answered: bool = True  # False: `on_error` decided

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"


def target(space: Space) -> tuple[dict, str | None, str] | None:
    """(settings, token, source) of the authz-svc that decides here, or None."""
    s = settings()
    if space.authz:
        token = crypto.reveal(space.authz_secret) if space.authz_secret else None
        return space.authz, token, "namespace"
    if s.authz_url:
        return {"url": s.authz_url, "on_error": s.authz_on_error, "timeout_s": 5, "actions": ACTIONS}, s.authz_token or None, "installation"  # fmt: skip
    return None


def short(value: Any, left: int = MAX_CONTEXT) -> Any:
    """Arguments for the decision, with very long texts and lists cut: authz-svc decides on what is done, not on a
    whole file. `check` tells it when something was cut (`context.truncated`)."""
    if isinstance(value, str):
        return value if len(value) <= left else value[:left] + "… (cut)"
    if isinstance(value, dict):
        return {str(k): short(v, 4000) for k, v in list(value.items())[:100]}
    if isinstance(value, list):
        return [short(v, 4000) for v in value[:100]]
    return value


def parse(status: int, body: Any) -> tuple[str, str] | None:
    """(decision, reason) from the answer; None when it is not one."""
    if status != 200 or not isinstance(body, dict):
        return None
    raw = body.get("decision")
    if not isinstance(raw, (bool, str)) or (word := WORDS.get(raw)) is None:
        return None
    ctx = body["context"] if isinstance(body.get("context"), dict) else {}
    if raw is False and ctx.get("ask") is True:
        word = "ask"
    return word, str(ctx.get("reason") or body.get("reason") or "")[:500]


async def check(space: Space, action: str, subject: dict, resource: dict, context: dict | None = None, *,
                actor: str = "") -> Decision:  # fmt: skip
    """Ask the authz-svc. Never raises: a problem is a decision too (`on_error`)."""
    try:
        conf = target(space)
    except crypto.SecretsUnavailable as e:
        return Decision("deny", str(e), "namespace")
    if conf is None or action not in conf[0].get("actions", ACTIONS):
        return Decision("allow", "no authz-svc is asked about this")
    cfg, token, source = conf
    props = {"namespace": space.key, "namespace_id": str(space.id), "labels": space.labels}
    sent = short(context or {})
    if sent != (context or {}):
        sent["truncated"] = True
    payload = {
        "subject": {**subject, "properties": {**props, **(subject.get("properties") or {})}},
        "action": {"name": action},
        "resource": resource,
        "context": Redactor([token]).value(sent),
    }
    headers = {"X-Request-ID": uuid.uuid4().hex} | ({"Authorization": f"Bearer {token}"} if token else {})
    try:
        r = await egress.request(
            "POST", cfg["url"], json=payload, headers=headers, timeout_s=cfg.get("timeout_s", 5)
        )
        got = parse(r.status_code, r.json())
        why = f"authz-svc answered {r.status_code} without a decision"
    except egress.EgressError as e:
        got, why = None, f"authz-svc: {e}"
    except ValueError:
        got, why = None, "authz-svc did not answer with JSON"
    if got is None:
        log.warning("authz for %s: %s", space.key, why)
        out = Decision(cfg.get("on_error", "deny"), why, source, answered=False)
    else:
        out = Decision(*got, source)
    await audit.record(space.id, actor or f"{subject['type']}:{subject['id']}", f"authz.{action}", str(resource.get("id")),
                       out.decision, {"reason": out.reason, "run_id": (context or {}).get("run_id")})  # fmt: skip
    return out


def agent_subject(space: Space, agent: dict) -> dict:
    return {
        "type": "agent",
        "id": spaces.shown(space.id, agent["key"]),
        "properties": {"name": agent.get("name")},
    }


def run_context(ctx) -> dict:
    """What a decision inside a run may depend on."""
    t = ctx.trigger or {}
    return {"run_id": str(ctx.run_id), "kind": ctx.kind, "client": t.get("client"), "user": t.get("user"),
            "conversation": t.get("conversation") if ctx.kind == "chat" else None,
            "task_group": t.get("task_group"), "task": t.get("task"), "metadata": t.get("metadata") or {}}  # fmt: skip


def tool_guard(space: Space, ctx):
    """What `features/tools.call` runs before each tool of a managed run: None = go ahead, else the refusal that
    the model gets. `ask` puts the call before a person (runners/approval.py); Stop ends the run there."""
    from ..runners import approval  # lazy: approval imports the tool registry

    async def guard(name: str, args: dict) -> dict | None:
        d = await check(space, "tool.call", agent_subject(space, ctx.agent), {"type": "tool", "id": name},
                        {**run_context(ctx), "arguments": ctx.redactor.value(args)})  # fmt: skip
        # accept_for_run is for what the person saw: this tool with these arguments
        seen = f"{name} {hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()}"
        if d.decision == "ask" and seen not in ctx.approved_tools:
            request = {"tool": name, "arguments": ctx.redactor.value(args), "reason": d.reason}
            answer = await approval.ask(
                ctx, "tool", request, f"Use {name}" + (f": {d.reason}" if d.reason else "")
            )
            if answer == "acceptForSession":
                ctx.approved_tools.add(seen)
            if answer not in approval.ACCEPT:
                return {
                    "error": "a person did not approve this action: do not try it again",
                    "decision": answer,
                }
        elif d.decision == "deny":
            return {
                "error": f"not allowed: {d.reason or 'the authorization service refused'}",
                "decision": "deny",
            }
        return None

    return guard


SHELL = re.compile(r"((/usr(/local)?)?/bin/)?(bash|sh|zsh)")


def plain(command: str) -> str:
    """Codex runs every command as `/bin/bash -lc '<command>'`: a rule is about what is inside."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    shell = len(parts) == 3 and SHELL.fullmatch(parts[0])  # never a program of the checkout with such a name
    return parts[2] if shell and parts[1] in ("-lc", "-c") else command


async def codex_decision(space: Space, ctx, kind: str, request: dict) -> str | None:
    """A command or file change that Codex wants approved: `accept`, `decline`, or None = a person decides."""
    if target(space) is None:
        return None
    if command := request.get("command"):
        request = {**request, "command": (command := plain(str(command)))}
    d = await check(space, f"codex.{kind}", agent_subject(space, ctx.agent),
                    {"type": kind, "id": (command or str(request.get("grantRoot") or "files"))[:300]},
                    {**run_context(ctx), "request": request})  # fmt: skip
    if d.source == "none":
        return None  # the authz-svc is not asked about this action
    return {"allow": "accept", "deny": "decline"}.get(d.decision)
