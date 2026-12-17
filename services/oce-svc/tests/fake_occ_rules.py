"""The fixed rules of FakeOcc (tests/fake_occ.py), split out to keep that file under 500 lines: its route table
and what it checks in Configuration values.

Values, like OCC: a provider `apiKey` must be `${OCE_MODEL_API_KEY}`, no `$include`, and `agents.entries` holds
only `main` (with `identity.name` and `description`).

Stricter than OCC on purpose: any other string with a `${NAME}` or `${NAME:-x}` that the OpenClaw runtime would
replace with an environment variable is refused (400). The real OCC stores such values, and the runtime then
fails its config load at every deploy (an unset variable) or puts a secret into the text (a set one, like
OCE_MODEL_API_KEY). The escape `$${NAME}` is fine. The pattern is OCC's own
(.data/oce/src/packages/occ/src/environment-references.ts).
"""

import json
import re
from typing import Any

KEY_REF = "${OCE_MODEL_API_KEY}"
ENV_REF = re.compile(r"\$(\$)?\{[A-Z_][A-Z0-9_]*(?::-([^${}]*))?\}")
_NS = r"/namespaces/([^/]+)"
# (method, path, handler, takes a body, allowed query names)
ROUTES = [
    ("GET", r"/installation", "installation", False, ()),
    ("GET", r"/namespaces", "ns_list", False, ()),
    ("POST", r"/namespaces", "ns_create", True, ()),
    ("GET", _NS, "ns_get", False, ()),
    ("GET", _NS + r"/credential-sources", "cs_list", False, ()),
    ("POST", _NS + r"/credential-sources", "cs_create", True, ()),
    ("GET", _NS + r"/credential-sources/([^/]+)", "cs_get", False, ()),
    ("PATCH", _NS + r"/credential-sources/([^/]+)", "cs_patch", True, ()),
    ("DELETE", _NS + r"/credential-sources/([^/]+)", "cs_delete", False, ()),
    ("POST", _NS + r"/configurations", "cfg_create", True, ()),
    ("GET", _NS + r"/configurations/([^/]+)", "cfg_get", False, ()),
    ("PATCH", _NS + r"/configurations/([^/]+)", "cfg_patch", True, ()),
    ("DELETE", _NS + r"/configurations/([^/]+)", "cfg_delete", False, ()),
    ("GET", _NS + r"/agents", "agt_list", False, ()),
    ("POST", _NS + r"/agents", "agt_create", True, ()),
    ("GET", _NS + r"/agents/([^/]+)", "agt_get", False, ()),
    ("PATCH", _NS + r"/agents/([^/]+)", "agt_patch", True, ()),
    ("DELETE", _NS + r"/agents/([^/]+)", "agt_delete", False, ()),
    ("POST", _NS + r"/agents/([^/]+)/stop", "agt_stop", False, ("expectedActiveRevisionId",)),
    ("POST", _NS + r"/agents/([^/]+)/deploy", "agt_deploy", True, ()),
    ("GET", _NS + r"/agents/([^/]+)/deployments/([^/]+)", "dep_get", False, ()),
    ("GET", _NS + r"/agents/([^/]+)/revisions", "rev_list", False, ("limit", "cursor")),
    ("POST", r"/agents/([^/]+)/chat", "chat", True, ()),
]


class BadValues(Exception):
    """The values are refused: FakeOcc answers 400 INVALID_REQUEST with this message."""


def live_refs(text: str) -> list[str]:
    """The references in `text` that the runtime would substitute (an escape `$${NAME}` is none)."""
    return [m.group(0) for m in ENV_REF.finditer(text) if m.group(1) is None]


def _strings(value: Any, path: str = ""):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(item, f"{path}.{name}" if path else str(name))
    elif isinstance(value, list):
        for n, item in enumerate(value):
            yield from _strings(item, f"{path}[{n}]")
    elif isinstance(value, str):
        yield path, value


def check_values(values: Any) -> None:
    if not isinstance(values, dict):
        raise BadValues("values must be an object")
    if "$include" in json.dumps(values):
        raise BadValues("$include is not allowed in Configuration values")
    models = values.get("models")
    providers = models.get("providers") if isinstance(models, dict) else None
    for pid, p in (providers if isinstance(providers, dict) else {}).items():
        if not isinstance(p, dict) or p.get("apiKey") != KEY_REF:
            raise BadValues(f"models.providers.{pid}.apiKey must be {KEY_REF}")  # never echoes the value
    for path, text in _strings(values):
        if not re.fullmatch(r"models\.providers\.[^.]+\.apiKey", path) and live_refs(text):
            raise BadValues(f"{path} holds an environment reference: escape it as $${{NAME}}")
    agents = values.get("agents")
    entries = agents.get("entries") if isinstance(agents, dict) else None
    if entries is None:
        return
    if not isinstance(entries, dict) or list(entries) != ["main"] or not isinstance(entries["main"], dict):
        raise BadValues("agents.entries must hold only main")
    main = entries["main"]
    identity = main.get("identity", {})
    if set(main) - {"identity", "description"} or not isinstance(main.get("description", ""), str):
        raise BadValues("agents.entries.main: unknown setting")
    if (
        not isinstance(identity, dict)
        or set(identity) - {"name"}
        or not isinstance(identity.get("name", ""), str)
    ):
        raise BadValues("agents.entries.main.identity: unknown setting")
