"""Writes the part "Every call" of docs/OCE-API.md from the code (`make oce-api-doc`): what each call of /v1 needs, its
headers, its payload and a payload that works. tests/test_api_doc.py fails when the document is behind the code.
"""

import inspect
import json
import re
from collections.abc import Iterator
from pathlib import Path

from app.control import agents, catalog, channels, clients, namespaces, oce, runs, schedules, tasks
from app.control.router import create
from fastapi.routing import APIRoute

DOC = Path(__file__).resolve().parents[1] / "docs/OCE-API.md"
START, END = "<!-- every call: start (make oce-api-doc) -->", "<!-- every call: end -->"
SECTIONS = [
    ("installation", "Installation"), ("clients", "API keys of services (clients)"), ("namespaces", "Namespaces"),
    ("agents", "Agents"), ("skills", "Skill registry"), ("plugins", "Codex plugins"), ("sandboxes", "Sandboxes"),
    ("services", "Service adapters"), ("repositories", "Repositories"), ("authz", "authz-svc"),
    ("ask", "Mode 1: ask an agent"), ("runs", "Runs"), ("tasks", "Mode 2: assign tasks"),
    ("channels", "Channels and messages"), ("schedules", "Schedules"), ("audit", "Audit"),
    ("openclaw enterprise", "OpenClaw Enterprise's own API"),
]  # fmt: skip
EXAMPLES: dict[str, dict] = {
    "POST /clients": {"name": "shop-backend", "scopes": ["run"], "namespaces": ["team-a"]},
    "POST /namespaces": {"key": "team-a", "name": "Team A", "labels": {"team": "a", "project": "shop"}},
    "PATCH /namespaces/{namespace}": {"limits": {"max_tasks_per_group": 50, "max_parallel_tasks": 6}},
    "PUT /namespaces/{namespace}/openai": {
        "api_key": "sk-your-key", "models": [{"id": "gpt-5.6-terra", "efforts": ["low", "medium", "high"], "default_effort": "medium"}],
        "default_model": "gpt-5.6-terra"},
    "PUT /namespaces/{namespace}/authz": {
        "url": "https://authz.example.com/access/v1/evaluation", "token": "token-of-your-authz-svc", "on_error": "deny"},
    "PUT /namespaces/{namespace}/agents/{agent}": {
        "name": "Billing helper", "instructions": "You answer questions about invoices.", "skills": ["invoice-rules"],
        "tools": ["billing.*", "web_search"], "plugins": ["code-style"], "effort": "medium"},
    "PUT /namespaces/{namespace}/skills/{skill}": {
        "skill_md": "---\nname: Invoice rules\ndescription: How we write invoices\n---\nAlways show the tax."},
    "PUT /namespaces/{namespace}/sandboxes/{sandbox}": {
        "network": "off", "approval": "on-request", "cpus": "2", "memory": "4g", "timeout_s": 3600},
    "PUT /namespaces/{namespace}/plugins/{plugin}": {
        "marketplace": "https://github.com/acme/codex-plugins", "ref": "v1.4.0", "plugin": "code-style"},
    "PUT /namespaces/{namespace}/services/{service}": {
        "description": "Our billing system", "base_url": "https://billing.example.com/api", "auth": {"type": "bearer"},
        "secret": "token-of-billing",
        "tools": [{"name": "get_invoice", "description": "Read one invoice", "method": "GET", "path": "/invoices/{id}",
                   "params": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}]},
    "PUT /namespaces/{namespace}/repositories/{repository}": {
        "url": "https://github.com/acme/shop", "default_branch": "main", "token": "github-token"},
    "POST /namespaces/{namespace}/authz/check": {"agent": "assistant", "action": "tool.call", "resource": "billing.get_invoice"},
    "POST /namespaces/{namespace}/agents/{agent}/ask": {
        "message": "Is invoice 42 paid?", "conversation": "ticket-981", "user": "kim@example.com", "wait_s": 60},
    "POST /namespaces/{namespace}/runs/{run_id}/control": {"action": "stop"},
    "POST /namespaces/{namespace}/runs/{run_id}/message": {"text": "Use EUR, not USD"},
    "POST /namespaces/{namespace}/runs/{run_id}/approvals/{approval_id}": {"decision": "accept", "user": "kim@example.com"},
    "POST /namespaces/{namespace}/task-groups": {
        "name": "ISSUE-7: refunds", "context": "Customers must be able to ask for a refund.", "max_parallel": 3,
        "tasks": [
            {"key": "api", "title": "Refund API", "instructions": "Add POST /refunds with tests.", "agent": "coder", "repository": "shop"},
            {"key": "page", "title": "Refund page", "instructions": "Add the refund form.", "agent": "coder", "repository": "shop"},
            {"key": "check", "title": "Put it together", "instructions": "Connect page and API, run all tests.", "agent": "coder",
             "repository": "shop", "depends_on": ["api", "page"], "max_attempts": 3, "review": "person"}]},
    "POST /namespaces/{namespace}/task-groups/{group_id}/control": {"action": "pause"},
    "POST /namespaces/{namespace}/task-groups/{group_id}/tasks": {
        "tasks": [{"key": "docs", "title": "Document it", "instructions": "Describe the refund API.", "agent": "coder",
                   "repository": "shop", "depends_on": ["check"]}]},
    "POST /namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/review": {
        "decision": "rework", "feedback": "The button must say Refund.", "user": "kim@example.com"},
    "POST /namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/retry": {"feedback": "Use the existing Money type."},
    "POST /namespaces/{namespace}/task-groups/{group_id}/tasks/{task}/message": {"text": "The tests are in tests/refunds"},
    "PUT /namespaces/{namespace}/channels/{channel}": {
        "kind": "slack", "secret": "xoxb-your-bot-token", "to": "C0123456789", "events": ["task.review_needed", "approval.needed"],
        "link": "https://app.example.com/issues/{metadata.issue}"},
    "PUT /namespaces/{namespace}/schedules/{schedule}": {
        "agent": "assistant", "message": "Look for invoices that are more than 14 days late. List them.",
        "cron": "0 9 * * mon-fri", "timezone": "Europe/Berlin", "channels": ["team-slack"], "send": "when_needed"},
    "POST /namespaces/{namespace}/schedules/{schedule}/control": {"action": "run_now"},
}  # fmt: skip
CATALOG = ("skills", "sandboxes", "plugins", "services", "repositories")
LATER = ", often still as it was: the change takes some seconds"
ANSWERS = {
    "GET /status": "the [status](#status)", "GET /console": "the [addresses](#console-addresses)",
    "GET /bootstrap": "the [state](#bootstrap-state)", "POST /bootstrap": "the [state](#bootstrap-state)",
    "GET /clients": "a list of [clients](#client), without `key`", "POST /clients": "the [client](#client) with its `key`",
    "POST /clients/{client_id}/rotate": "the [client](#client) with its new `key`; the old one stops working at once",
    "GET /namespaces": "a list of [namespaces](#namespace)", "POST /namespaces": "the [namespace](#namespace)",
    "GET /namespaces/{namespace}": "the [namespace](#namespace)", "PATCH /namespaces/{namespace}": "the [namespace](#namespace)",
    "PUT /namespaces/{namespace}/openai": "the part `openai` of the [namespace](#namespace)",
    "PUT /namespaces/{namespace}/authz": "the settings without `token`, with `token_set` and `source`",
    "POST /namespaces/{namespace}/authz/check": "the [decision](#authz-check)",
    "GET /namespaces/{namespace}/agents": "a list of [agents](#agent), without `profile`",
    "GET /namespaces/{namespace}/agents/{agent}": "the [agent](#agent)",
    "PUT /namespaces/{namespace}/agents/{agent}": "the [agent](#agent)",
    **{f"GET /namespaces/{{namespace}}/{k}": "a list of [items](#catalog-item)" for k in CATALOG},
    **{f"{m} /namespaces/{{namespace}}/{k}/{{{one}}}": f"the [{one}](#catalog-item)" for m in ("GET", "PUT")
       for k, one in zip(CATALOG, ("skill", "sandbox", "plugin", "service", "repository"), strict=True)},
    "POST /namespaces/{namespace}/agents/{agent}/ask": "the [run](#run)",
    "GET /namespaces/{namespace}/runs": "a list of [runs](#run)", "GET /namespaces/{namespace}/runs/{run_id}": "the [run](#run)",
    "POST /namespaces/{namespace}/runs/{run_id}/control": f"the [run](#run){LATER}",
    "POST /namespaces/{namespace}/runs/{run_id}/message": "the [run](#run)",
    "POST /namespaces/{namespace}/runs/{run_id}/approvals/{approval_id}": "the [decision](#approval)",
    "GET /namespaces/{namespace}/runs/{run_id}/events": "[events](#events)",
    "POST /namespaces/{namespace}/task-groups": "the [task group](#task-group)",
    "GET /namespaces/{namespace}/task-groups": "a list of [task groups](#task-group)",
    "GET /namespaces/{namespace}/task-groups/{group_id}": "the [task group](#task-group)",
    "GET /namespaces/{namespace}/task-groups/{group_id}/events": "[events](#events)",
    "GET /namespaces/{namespace}/task-groups/{group_id}/tasks/{task}": "the [task](#task)",
    "POST /namespaces/{namespace}/task-groups/{group_id}/control": f"the [task group](#task-group){LATER}",
    "POST /namespaces/{namespace}/task-groups/{group_id}/tasks": "the [task group](#task-group)",
    **{f"POST /namespaces/{{namespace}}/task-groups/{{group_id}}/tasks/{{task}}/{w}": "the [task](#task)" + more
       for w, more in (("review", ""), ("retry", ""), ("cancel", LATER), ("message", ""))},
    "GET /namespaces/{namespace}/channels": "a list of [channels](#channel)",
    **{f"{m} /namespaces/{{namespace}}/channels/{{channel}}": "the [channel](#channel)" for m in ("GET", "PUT")},
    "POST /namespaces/{namespace}/channels/{channel}/test": '`{"ok": true}`; 502 `channel_failed` with the reason when it did not arrive',
    "GET /namespaces/{namespace}/deliveries": "a list of [deliveries](#delivery)",
    "POST /namespaces/{namespace}/deliveries/{delivery_id}/retry": "the [delivery](#delivery)",
    "GET /namespaces/{namespace}/schedules": "a list of [schedules](#schedule)",
    **{f"{m} /namespaces/{{namespace}}/schedules/{{schedule}}": "the [schedule](#schedule)" for m in ("GET", "PUT")},
    "POST /namespaces/{namespace}/schedules/{schedule}/control": "the [schedule](#schedule)",
    "GET /audit": "a list of [audit items](#audit-item)", "GET /namespaces/{namespace}/audit": "a list of [audit items](#audit-item)",
    **{f"{m} /occ/{{path}}": "OpenClaw Enterprise's own answer and status" for m in ("GET", "POST", "PUT", "PATCH", "DELETE")},
}  # fmt: skip
PATCH_OF_OCE = ("the same method, path, query and body as in OpenClaw Enterprise's API reference; "
                "oce-svc adds its own key")  # fmt: skip


def scope_of(route: APIRoute) -> str:
    """The scope that the route's dependencies ask for: `need(scope)` and `within(scope)` of control/auth.py."""
    todo, found = [route.dependant], []
    while todo:
        d = todo.pop()
        if inspect.isfunction(d.call) and "scope" in (held := inspect.getclosurevars(d.call).nonlocals):
            found.append(held["scope"])
        todo += d.dependencies
    return max(found, key=["read", "run", "configure", "admin"].index)


class Schemas:
    def __init__(self, spec: dict):
        self.all = spec["components"]["schemas"]

    def open(self, s: dict) -> dict:
        """The schema itself: without $ref, and without "or null"."""
        s = dict(s)
        if "allOf" in s and len(s["allOf"]) == 1:
            s |= s.pop("allOf")[0]
        if "anyOf" in s:
            some = [x for x in s["anyOf"] if x.get("type") != "null"]
            if len(some) == 1:
                s = {**some[0], **{k: v for k, v in s.items() if k != "anyOf"}}
        return (
            {**self.all[s["$ref"].rsplit("/", 1)[1]], **{k: v for k, v in s.items() if k != "$ref"}}
            if "$ref" in s
            else s
        )

    def rows(self, s: dict, at: str = "") -> Iterator[tuple[str, str, bool, str]]:
        """(field, type, required, notes) of every field, nested ones as `a.b` and `a[].b`."""
        for name, raw in (s.get("properties") or {}).items():
            f, path = self.open(raw), at + name
            if "properties" in f:  # its own words, not those of the class
                f["description"] = raw.get("description", "")
            yield path, self.kind(f), name in s.get("required", []), self.notes(f)
            inner = self.open(f["items"]) if f.get("type") == "array" and "items" in f else f
            if "properties" in inner:
                yield from self.rows(inner, path + ("[]." if f.get("type") == "array" else "."))

    def kind(self, f: dict) -> str:
        if "enum" in f:
            return " ".join(f"`{v}`" for v in f["enum"])
        if f.get("type") == "array":
            inner = self.open(f.get("items", {}))
            return f"list of {'objects' if 'properties' in inner else self.kind(inner)}"
        return {"integer": "whole number", "object": "object"}.get(f.get("type", ""), f.get("type", "any"))

    def notes(self, f: dict) -> str:
        out = [f.get("description", "").replace("\n", " ").rstrip(".")]
        low, high = f.get("minimum"), f.get("maximum")
        if low is not None or high is not None:
            out.append(
                f"{low:g}–{high:g}"
                if None not in (low, high)
                else f"at least {low:g}" if high is None else f"at most {high:g}"
            )
        if (most := f.get("maxLength") or f.get("maxItems") or f.get("maxProperties")) and "pattern" not in f:
            out.append(f"at most {most:,}" + (" characters" if "maxLength" in f else ""))
        if pattern := f.get("pattern") or (
            self.open(f["items"]).get("pattern") if isinstance(f.get("items"), dict) else None
        ):
            out.append(f"pattern `{pattern}`")
        if "default" in f and f["default"] not in (None, "", [], {}):
            shown = json.dumps(f["default"])
            out.append(f"default `{shown}`" if len(shown) < 90 else "default: all of them")
        return "; ".join(x for x in out if x).replace("|", "\\|")


def pretty(value: object, indent: int = 0) -> str:
    """JSON with every part that fits on one line on one line."""
    line = json.dumps(value, ensure_ascii=False)
    if len(line) + indent <= 110 or not isinstance(value, (dict, list)) or not value:
        return line
    pad = " " * (indent + 2)
    if isinstance(value, dict):
        inner = [f"{pad}{json.dumps(k)}: {pretty(v, indent + 2)}" for k, v in value.items()]
    else:
        inner = [pad + pretty(v, indent + 2) for v in value]
    left, right = "{}" if isinstance(value, dict) else "[]"
    return f"{left}\n" + ",\n".join(inner) + f"\n{' ' * indent}{right}"


def call(route: APIRoute, method: str, op: dict, schemas: Schemas) -> str:
    name = f"{method} {route.path.replace(':path}', '}')}"
    out = [f"#### `{method} /v1{name.split(' ', 1)[1]}`", f"{op['summary']}. Scope: `{scope_of(route)}`."]
    if text := (op.get("description") or "").replace("\n", " "):
        out.append(text)
    headers = ["`x-api-key` (required)"]
    body = (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
    if body or method in ("POST", "PUT", "PATCH") and "/occ/" in name:
        headers.append("`content-type: application/json`")
    for p in op.get("parameters", []):
        if p["in"] == "header" and p["name"].lower() != "x-api-key":
            headers.append(f"`{p['name']}` (optional: {p.get('description', '')})")
    if name.endswith("/events"):
        headers.append("`Last-Event-ID` (optional: go on after this event)")
    out.append("Headers: " + ", ".join(headers) + ".")
    if query := [p for p in op.get("parameters", []) if p["in"] == "query"]:
        shown = []
        for p in query:
            f = schemas.open(p["schema"])
            notes = "; ".join(
                x
                for x in (
                    schemas.kind(f),
                    schemas.notes({**f, "description": p.get("description") or f.get("description", "")}),
                )
                if x
            )
            shown.append(f"`{p['name']}` ({notes})")
        out.append("Query: " + ", ".join(shown) + ".")
    if body:
        rows = [
            f"| `{n}` | {t} | {'**yes**' if need else 'no'} | {why} |"
            for n, t, need, why in schemas.rows(schemas.open(body))
        ]
        out.append("\n".join(["| Field | Type | Required | Notes |", "|---|---|---|---|", *rows]))
        out.append(f"```json\n{pretty(EXAMPLES[name])}\n```")
    elif "/occ/" in name:
        out.append(f"Payload: {PATCH_OF_OCE}.")
    elif method in ("POST", "PUT", "PATCH"):
        out.append("Payload: none.")
    good = [code for code in op["responses"] if code.startswith("2")]
    out.append(
        "Answer: "
        + ", ".join(sorted(f"`{c}`" for c in good))
        + (" without a body." if good == ["204"] else f": {ANSWERS[name]}.")
    )
    return "\n\n".join(out)


def calls(spec: dict) -> list[tuple[APIRoute, str]]:
    """Every call of the OpenAPI document with its route; a call of a router that is not listed here is an error."""
    parts = (oce, clients, namespaces, agents, catalog, runs, tasks, channels, schedules)
    by_call = {
        (r.path_format, m): r
        for p in parts
        for r in p.router.routes
        if isinstance(r, APIRoute)
        for m in r.methods
    }
    return [(by_call[path, m.upper()], m.upper()) for path, ops in spec["paths"].items() for m in ops]


def render() -> str:
    spec = create().openapi()
    schemas, by_tag = Schemas(spec), {tag: [] for tag, _ in SECTIONS}
    for route, method in calls(spec):
        op = spec["paths"][route.path_format][method.lower()]
        by_tag[op["tags"][-1]].append(call(route, method, op, schemas))
    parts = []
    for tag, title in SECTIONS:
        parts += [f"### Calls: {title}", *by_tag[tag]]
    return "\n\n".join(parts)


def put_in(doc: str, text: str) -> str:
    before, rest = doc.split(START)
    return f"{before}{START}\n\n{text}\n\n{END}{rest.split(END)[1]}"


def anchors(doc: str) -> set[str]:
    """The link targets of the headings, as GitHub makes them."""
    heads = re.findall(r"^#+ (.+)$", re.sub(r"```.*?```", "", doc, flags=re.S), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in heads}


def main() -> None:
    doc = DOC.read_text()
    DOC.write_text(put_in(doc, render()))
    print(f"{DOC}: {len(calls(create().openapi()))} calls")


if __name__ == "__main__":
    main()
