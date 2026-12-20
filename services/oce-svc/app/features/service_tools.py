"""Service adapters as tools (R91, docs/OCE-API.md#services): an external service's calls, described by JSON Schema,
become tools `service.tool` of the agents that list them. The secret stays here: the model and the sandbox never see
it, and it is cut out of every answer.

On the wire the name is `service__tool`: OpenAI and MCP take no dot in a tool name.
"""

import json
import logging
import re
from typing import Any
from urllib.parse import quote

from ..models import Resource, Space
from ..utils import crypto, egress, spaces
from ..utils.redact import Redactor

log = logging.getLogger("oce.service_tools")
SEP = "__"
MAX_ANSWER = 30_000
PARAM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def wire(service: str, tool: str) -> str:
    return f"{service}{SEP}{tool}"


def public(name: str) -> str:
    """`billing__get_invoice` → `billing.get_invoice`: the name in settings, audit and authz."""
    return name.replace(SEP, ".", 1)


def problems(schema: dict, args: dict) -> str | None:
    """The first thing wrong with the arguments, in words for the model. The service checks the rest."""
    props = schema.get("properties") or {}
    for name in schema.get("required") or []:
        if args.get(name) is None:
            return f"missing argument '{name}'"
    for name, value in args.items():
        if name not in props:
            if schema.get("additionalProperties", False) is False:
                return f"unknown argument '{name}'"
            continue
        p = props[name]
        want = p.get("type") if isinstance(p, dict) else None
        if value is None or not isinstance(want, str) or want not in TYPES:
            continue
        if not isinstance(value, TYPES[want]) or (isinstance(value, bool) and want in ("integer", "number")):
            return f"argument '{name}' must be {want}"
        if isinstance(p.get("enum"), list) and value not in p["enum"]:
            return f"argument '{name}' must be one of {json.dumps(p['enum'])}"
    return None


def build(spec: dict, tool: dict, args: dict) -> tuple[str, dict | None, dict | None]:
    """(url, query, body) of one call. Path params are escaped, so a value never changes the path."""
    used = set(PARAM.findall(tool["path"]))

    def fill(m: re.Match) -> str:
        value = args.get(m.group(1))
        text = (
            json.dumps(value)
            if isinstance(value, (bool, dict, list))
            else str(value if value is not None else "")
        )
        if text.strip() in ("", ".", ".."):
            raise ValueError(f"argument '{m.group(1)}' must not be empty")
        return quote(text, safe="")

    url = spec["base_url"] + PARAM.sub(fill, tool["path"])
    rest = {k: v for k, v in args.items() if k not in used and v is not None}
    if tool["method"] in ("GET", "DELETE"):
        flat = {k: json.dumps(v) if isinstance(v, (dict, list, bool)) else v for k, v in rest.items()}
        return url, flat or None, None
    return url, None, rest


def auth_headers(spec: dict, secret: str | None) -> dict[str, str]:
    auth = spec.get("auth") or {}
    if auth.get("type") == "bearer" and secret:
        return {"Authorization": f"Bearer {secret}"}
    if auth.get("type") == "header" and secret:
        return {auth["header"]: secret}
    return {}


def handler(space: Space, res: Resource, tool: dict):
    async def call(c, args: dict) -> Any:
        if wrong := problems(tool["params"], args):
            return {"error": wrong}
        try:
            url, query, body = build(res.spec, tool, args)
        except ValueError as e:
            return {"error": str(e)}
        secret = crypto.reveal(res.secret) if res.secret else None
        trigger = c.trigger or {}
        headers = {"Accept": "application/json", "X-OCE-Namespace": space.key, "X-OCE-Run": str(c.run_id),
                   "X-OCE-Agent": spaces.shown(space.id, c.agent_key), **auth_headers(res.spec, secret)}  # fmt: skip
        if user := trigger.get("user"):
            headers["X-OCE-User"] = quote(str(user), safe="@._-+: ")
        try:
            r = await egress.request(tool["method"], url, headers=headers, params=query, json=body,
                                     timeout_s=res.spec.get("timeout_s", 30))  # fmt: skip
        except egress.EgressError as e:
            return {"error": f"{res.key}: {e}"}
        return answer(r, Redactor([secret]))

    return call


def answer(r, redactor: Redactor) -> dict:
    """The status and the data without the secret. JSON is parsed first: its escapes (`\\/`) would hide the secret."""
    text = r.text
    try:
        data: Any = redactor.value(json.loads(text))
        text = json.dumps(data, ensure_ascii=False)
        if any(s in text for s in redactor.secrets):  # as a number
            data = text = redactor.text(text)
    except ValueError:
        data = text = redactor.text(text)
    if len(text) > MAX_ANSWER:
        data = text[:MAX_ANSWER] + "\n… (cut)"
    out = {"status": r.status_code, "data": data}
    return out if 200 <= r.status_code < 300 else {"error": f"the service answered {r.status_code}", **out}


async def specs(space: Space, patterns: list[str]) -> list:
    """The ToolSpecs of the namespace's services that the agent's list allows."""
    from .tools import ToolSpec  # lazy: tools.py imports this module

    out = []
    if not patterns:
        return out
    for res in await spaces.resources(space.id, "service"):
        for t in res.spec["tools"]:
            if spaces.tool_allowed(patterns, f"{res.key}.{t['name']}"):
                schema = {"additionalProperties": False, **t["params"]}
                out.append(ToolSpec(wire(res.key, t["name"]), t["description"], schema, ("service", res.key),
                                    handler(space, res, t)))  # fmt: skip
    return out
