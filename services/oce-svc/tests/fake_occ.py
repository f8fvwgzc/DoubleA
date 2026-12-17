"""An in-memory OpenClaw Enterprise control plane (OCC) for unit tests: an httpx.MockTransport (R88, R90).

It answers like the real OCC where oce-svc depends on it (.data/oce/src docs/reference/api.md and the
2026-12-17 live probe): `{data, meta}` / `{error: {code, message}, meta: {requestId}}`, x-api-key on every
call, ids as `ns_<uuid4>` / `cs_` / `cfg_` / `agt_` / `rev_` / `ins_`, no query strings, no body where an
operation takes none.

    fake = FakeOcc().install()      # occ.client() now talks to it (test URL and key); FakeOcc.uninstall()
    fake.chat_scripts[agent_id] = [reply("hi")]     # builders in fake_occ_chat.py

- Namespaces: POST → `provisioning`, `ready` on the next GET (one or list). Writes inside a Namespace that is
  not ready → 409 NAMESPACE_NOT_READY. Names must match ^[a-z0-9][a-z0-9-]*$; a taken name → 409, and so is the
  name of a deleted Namespace (OCC keeps it reserved): `fake.delete_namespace(ns_id)`.
- Credential Sources keep their secret in `fake.secrets` (never in a response); a taken name → 409; DELETE →
  409 while an Agent uses it.
- Configurations: generation 1, PATCH bumps it (409 on a stale expectedGeneration); 400 for values that
  tests/fake_occ_rules.py refuses (a provider apiKey that is not `${OCE_MODEL_API_KEY}`, `$include`, an
  `agents.entries` other than `main`, an unescaped `${NAME}` in any other string); DELETE → 409 while an Agent
  uses it, also one that is being deleted.
- Agents: PATCH takes no `name` (OCC cannot rename). `desiredRuntimeState` turns `running` when a deploy is
  accepted and stays so when the deploy fails; `activeRevisionId` only moves when a deploy succeeds, so after a
  failed redeploy it still names the revision before (like OCC). `fake.pods` holds the Agents with a workload:
  from the deploy on, also after a failed one, until stop or delete. stop takes no body (a body → 400), sets
  `stopped` and clears the pod and `activeRevisionId` at once (OCC does that a moment later). deploy needs
  {"development": true} for embedded. A deployment shows the statuses in `fake.deploy_steps` on its next GETs,
  then `succeeded`, or `failed` with `fake.fail_next_deploy` (e.g. BILLING). `fake.settle()` finishes every
  pending one. GET …/revisions lists an Agent's revisions, newest first, with `deploymentStatus`. A pending
  deployment ends `failed` without being a failure when a newer deploy of the Agent is accepted (error code
  REVISION_SUPERSEDED) or the Agent is stopped or deleted (REVISION_STOPPED), like OCC.
- DELETE of an Agent is asynchronous, like OCC: the Agent turns `deleting` and stays listed, with its name taken
  (POST → 409), its Configuration and Source in use, PATCH and deploy → 409, stop and a second DELETE → the same
  Agent. It is gone after `fake.teardown_gets` GETs of it (1; None: only `fake.finish_delete(agent_id)` ends it).
- Chat (POST /agents/{id}/chat): 400 for x-openclaw-* headers, a query, model ≠ "openclaw" or a bad user
  label; 404 unknown Agent; 503 while not running; else the next script from `fake.chat_scripts[agent_id]`.
- `fake.down = True` → connect errors; `fake.fail(method, path_regex, status, code)` → one injected error.
- Every request is in `fake.requests`: {method, path, query, headers (lowercase), json}; `fake.calls(...)`.
"""

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from app.utils import occ

from .fake_occ_chat import answer
from .fake_occ_rules import KEY_REF, ROUTES, BadValues, check_values

__all__ = ["BILLING", "KEY_REF", "FakeOcc"]
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
NOW = "2026-12-17T00:00:00.000Z"
# What the live probe saw when the workspace's OpenAI account had no credits.
BILLING = {"code": "RUNTIME_MODEL_PROBE_FAILED", "message": "The runtime startup model check failed.",
           "data": {"runtimeFailure": {"component": "gateway", "check": "model",
                                       "code": "RUNTIME_MODEL_PROBE_FAILED",
                                       "cause": {"kind": "PROBE_STATUS", "detail": "billing"}}}}  # fmt: skip


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4()}"


class Err(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(status, code, message)
        self.status, self.code, self.message = status, code, message


def bad(message: str) -> Err:
    return Err(400, "INVALID_REQUEST", message)


NOT_FOUND = "The requested platform resource was not found."
IN_USE = "The requested operation conflicts with the current resource state."
SUPERSEDED = {"code": "REVISION_SUPERSEDED", "message": "Deployment was superseded by a newer revision."}
STOPPED = {"code": "REVISION_STOPPED", "message": "Deployment ended because the Agent was stopped."}


class FakeOcc:
    def __init__(self, api_key: str = occ.TEST_KEY, url: str = occ.TEST_URL):
        self.api_key, self.url = api_key, url
        self.installation_id = new_id("ins")
        self.namespaces: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}
        self.secrets: dict[str, str] = {}  # Credential Source id → secret (never sent back)
        self.configurations: dict[str, dict] = {}
        self.agents: dict[str, dict] = {}
        self.deployments: dict[str, dict] = {}  # in the order they were made
        self.pods: set[str] = set()  # Agent ids with a workload (a failed deploy keeps its pod until stop)
        self.reserved: set[str] = set()  # names of deleted Namespaces
        self.chat_scripts: dict[str, list] = {}
        self.requests: list[dict] = []
        self.deploy_steps: list[str] = ["queued", "running"]
        self.fail_next_deploy: dict | None = None  # the `error` of the next deployment, e.g. BILLING
        self.teardown_gets: int | None = 1  # GETs that still show a deleted Agent (None: until finish_delete)
        self._teardown: dict[str, int | None] = {}  # Agent id being deleted → GETs left
        self.down = False
        self._fails: list[tuple[str, re.Pattern, int, str, str]] = []

    # ---- wiring and helpers for tests ----
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def install(self) -> FakeOcc:
        occ.use_transport(self.transport(), url=self.url, api_key=self.api_key)
        return self

    @staticmethod
    def uninstall() -> None:
        occ.use_transport(None)

    def fail(self, method: str, path: str, status: int, code: str, message: str = "injected", times: int = 1):
        """The next `times` requests matching method + path regex (fullmatch) answer this error."""
        self._fails += [(method, re.compile(path), status, code, message)] * times

    def calls(self, method: str | None = None, path: str | None = None) -> list[dict]:
        """Recorded requests, filtered by method and a path regex (fullmatch)."""
        return [r for r in self.requests if (method is None or r["method"] == method)
                and (path is None or re.fullmatch(path, r["path"]))]  # fmt: skip

    def settle(self) -> None:
        """Every pending deployment finishes now."""
        for d in self.deployments.values():
            if d["status"] in ("queued", "running"):
                d["_steps"] = []
                self._advance(d)

    def finish_delete(self, agent_id: str | None = None) -> None:
        """The teardown of this Agent (None: of every Agent being deleted) ended: it is gone now."""
        for i in [agent_id] if agent_id else list(self._teardown):
            self._teardown.pop(i, None)
            self.agents.pop(i, None)

    def _end_pending(self, agent_id: str, error: dict) -> None:
        """The Agent's deployments still under way end `failed` with this error (superseded or stopped)."""
        for d in self.deployments.values():
            if d["agentId"] == agent_id and d["status"] in ("queued", "running"):
                d.update(status="failed", error=dict(error))

    def delete_namespace(self, ns_id: str) -> None:
        """A person deleted the Namespace in the Console: all in it is gone and its name stays reserved."""
        self.reserved.add(self.namespaces.pop(ns_id)["name"])
        for store in (self.agents, self.configurations, self.sources):
            for item_id in [i for i, item in store.items() if item["namespaceId"] == ns_id]:
                del store[item_id]
                self.pods.discard(item_id)
                self._teardown.pop(item_id, None)
                self.secrets.pop(item_id, None)

    # ---- transport ----
    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        raw = request.read()
        rec = {"method": request.method, "path": request.url.path, "query": request.url.query.decode(),
               "headers": {k.lower(): v for k, v in request.headers.items()}, "json": None}  # fmt: skip
        self.requests.append(rec)
        request_id = "req_" + str(uuid.uuid4())
        try:
            if request.headers.get("x-api-key") != self.api_key:
                raise Err(401, "UNAUTHENTICATED", "The caller did not provide valid credentials.")
            if raw:
                if "application/json" not in request.headers.get("content-type", ""):
                    raise Err(415, "UNSUPPORTED_MEDIA_TYPE", "The request content type is not supported.")
                try:
                    rec["json"] = json.loads(raw)
                except ValueError:
                    raise bad("The request body is not valid JSON.") from None
            out = self._dispatch(request, rec, bool(raw))
        except Err as e:
            return httpx.Response(e.status, json={"error": {"code": e.code, "message": e.message},
                                                  "meta": {"requestId": request_id}})  # fmt: skip
        if isinstance(out, httpx.Response):
            return out
        status, data = out
        if status == 204:
            return httpx.Response(204)
        return httpx.Response(status, json={"data": data, "meta": {"requestId": request_id}})

    def _dispatch(self, request: httpx.Request, rec: dict, has_body: bool) -> Any:
        method, path = rec["method"], rec["path"]
        for i, (m, p, status, code, message) in enumerate(self._fails):
            if m == method and p.fullmatch(path):
                del self._fails[i]
                raise Err(status, code, message)
        known = False
        for m, pattern, name, takes_body, query in ROUTES:
            match = re.fullmatch(pattern, path)
            if not match:
                continue
            known = True
            if m != method:
                continue
            if rec["query"] and any(k not in query for k in httpx.QueryParams(rec["query"])):
                raise bad("This operation takes no query parameters.")
            if has_body and not takes_body:
                raise bad("This operation takes no request body.")
            body = rec["json"]
            if takes_body and not isinstance(body, dict):
                raise bad("The request body must be a JSON object.")
            return getattr(self, name)(request, body, *match.groups())
        if known:
            raise Err(405, "METHOD_NOT_ALLOWED", "The method is not allowed for this resource.")
        raise Err(404, "NOT_FOUND", NOT_FOUND)

    # ---- lookups ----
    def _ns(self, ns_id: str, write: bool = False) -> dict:
        ns = self.namespaces.get(ns_id)
        if ns is None:
            raise Err(404, "NOT_FOUND", NOT_FOUND)
        if write and ns["status"] != "ready":
            raise Err(409, "NAMESPACE_NOT_READY", "The requested Namespace is not ready.")
        return ns

    @staticmethod
    def _in(store: dict, ns_id: str, item_id: str) -> dict:
        item = store.get(item_id)
        if item is None or item["namespaceId"] != ns_id:
            raise Err(404, "NOT_FOUND", NOT_FOUND)
        return item

    # ---- installation and namespaces ----
    def installation(self, _r, _b) -> tuple:
        return 200, {"id": self.installation_id, "name": "DoubleA dev", "createdAt": NOW}

    def _ready(self, ns: dict) -> dict:
        if ns["status"] == "provisioning":
            ns["status"] = "ready"
        return dict(ns)

    def ns_list(self, _r, _b) -> tuple:
        return 200, [self._ready(ns) for ns in self.namespaces.values()]

    def ns_create(self, _r, body: dict) -> tuple:
        name = body.get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name) or len(name) > 63:
            raise bad("name must match ^[a-z0-9][a-z0-9-]*$")
        if name in self.reserved or any(ns["name"] == name for ns in self.namespaces.values()):
            raise Err(409, "RESOURCE_CONFLICT", "A Namespace with this name already exists.")
        ns = {"id": new_id("ns"), "name": name, "status": "provisioning", "createdAt": NOW}
        self.namespaces[ns["id"]] = ns
        return 201, dict(ns)

    def ns_get(self, _r, _b, ns_id: str) -> tuple:
        return 200, self._ready(self._ns(ns_id))

    # ---- credential sources ----
    def _used(self, ns_id: str, cs_id: str) -> bool:
        for a in self.agents.values():
            auth = a["harnessAuth"] or {}
            ids = {c.get("sourceId") for c in a["credentialSources"]} | {auth.get("sourceId")}
            if a["namespaceId"] == ns_id and cs_id in ids:
                return True
        return False

    def cs_list(self, _r, _b, ns_id: str) -> tuple:
        self._ns(ns_id)
        return 200, [dict(s) for s in self.sources.values() if s["namespaceId"] == ns_id]

    def cs_create(self, _r, body: dict, ns_id: str) -> tuple:
        self._ns(ns_id, write=True)
        if body.get("type") != "static":
            raise bad("type must be static")
        if not isinstance(body.get("name"), str) or not body["name"]:
            raise bad("name is required")
        if not isinstance(body.get("secret"), str) or not body["secret"]:
            raise bad("secret is required")
        if any(x["namespaceId"] == ns_id and x["name"] == body["name"] for x in self.sources.values()):
            raise Err(409, "RESOURCE_CONFLICT", "A Credential Source with this name already exists.")
        cs_id = new_id("cs")
        ref = {"id": cs_id, "kind": "credential_source", "namespaceId": ns_id}
        src = {"id": cs_id, "name": body["name"], "namespaceId": ns_id, "type": "static", "state": "ready",
               "ref": ref, "createdAt": NOW}  # fmt: skip
        if "config" in body:
            src["config"] = body["config"]
        self.sources[cs_id], self.secrets[cs_id] = src, body["secret"]
        return 201, dict(src)

    def cs_get(self, _r, _b, ns_id: str, cs_id: str) -> tuple:
        return 200, dict(self._in(self.sources, ns_id, cs_id))

    def cs_patch(self, _r, body: dict, ns_id: str, cs_id: str) -> tuple:
        self._ns(ns_id, write=True)
        src = self._in(self.sources, ns_id, cs_id)
        if set(body) - {"secret", "config", "name"}:
            raise bad("unknown field")
        if "secret" in body:
            if not isinstance(body["secret"], str) or not body["secret"]:
                raise bad("secret must be a non-empty string")
            self.secrets[cs_id] = body["secret"]
        src.update({k: v for k, v in body.items() if k != "secret"})
        return 200, dict(src)

    def cs_delete(self, _r, _b, ns_id: str, cs_id: str) -> tuple:
        self._ns(ns_id, write=True)
        self._in(self.sources, ns_id, cs_id)
        if self._used(ns_id, cs_id):
            raise Err(409, "RESOURCE_CONFLICT", IN_USE)
        del self.sources[cs_id], self.secrets[cs_id]
        return 204, None

    # ---- configurations ----
    @staticmethod
    def _check_values(values: Any) -> None:
        try:
            check_values(values)
        except BadValues as e:
            raise bad(str(e)) from None

    def cfg_create(self, _r, body: dict, ns_id: str) -> tuple:
        self._ns(ns_id, write=True)
        if body.get("kind") != "agent":
            raise bad("kind must be agent")
        self._check_values(body.get("values"))
        cfg = {"id": new_id("cfg"), "namespaceId": ns_id, "kind": "agent", "generation": 1,
               "values": body["values"], "createdAt": NOW}  # fmt: skip
        self.configurations[cfg["id"]] = cfg
        return 201, dict(cfg)

    def cfg_get(self, _r, _b, ns_id: str, cfg_id: str) -> tuple:
        return 200, dict(self._in(self.configurations, ns_id, cfg_id))

    def cfg_patch(self, _r, body: dict, ns_id: str, cfg_id: str) -> tuple:
        self._ns(ns_id, write=True)
        cfg = self._in(self.configurations, ns_id, cfg_id)
        if set(body) - {"values", "expectedGeneration"}:
            raise bad("unknown field")
        expected = body.get("expectedGeneration")
        if expected is not None and expected != cfg["generation"]:
            raise Err(409, "RESOURCE_CONFLICT", "The Configuration is at another generation.")
        self._check_values(body.get("values"))
        cfg.update(values=body["values"], generation=cfg["generation"] + 1)
        return 200, dict(cfg)

    def cfg_delete(self, _r, _b, ns_id: str, cfg_id: str) -> tuple:
        self._ns(ns_id, write=True)
        self._in(self.configurations, ns_id, cfg_id)
        if any(a["configurationId"] == cfg_id for a in self.agents.values()):
            raise Err(409, "RESOURCE_CONFLICT", IN_USE)
        del self.configurations[cfg_id]
        return 204, None

    # ---- agents ----
    def _bindings(self, ns_id: str, body: dict, agent: dict | None = None) -> None:
        """Check configurationId, credentialSources and harnessAuth like OCC (PATCH: the rest from `agent`)."""
        cfg_id = body.get("configurationId", agent and agent["configurationId"])
        self._in(self.configurations, ns_id, cfg_id or "")
        sources = body.get("credentialSources", agent["credentialSources"] if agent else [])
        if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
            raise bad("credentialSources must be a list of {sourceId}")
        for s in sources:
            self._in(self.sources, ns_id, s.get("sourceId") or "")
        auth = body.get("harnessAuth", agent and agent["harnessAuth"])
        if auth is not None and not isinstance(auth, dict):
            raise bad("harnessAuth must be an object or null")
        ids = {s["sourceId"] for s in sources}
        if auth and auth.get("method") == "credential_source" and auth.get("sourceId") not in ids:
            raise bad("harnessAuth.sourceId must be one of credentialSources")

    def agt_list(self, _r, _b, ns_id: str) -> tuple:
        self._ns(ns_id)
        return 200, [dict(a) for a in self.agents.values() if a["namespaceId"] == ns_id]

    def agt_create(self, _r, body: dict, ns_id: str) -> tuple:
        self._ns(ns_id, write=True)
        name = body.get("name")
        if not isinstance(name, str) or not name or len(name) > 200:
            raise bad("name is required")
        if not isinstance(body.get("configurationId"), str):
            raise bad("configurationId is required")
        mode = body.get("executionMode", "embedded")
        if mode not in ("embedded", "dedicated"):
            raise bad("executionMode must be embedded or dedicated")
        self._bindings(ns_id, body)
        if any(a["namespaceId"] == ns_id and a["name"] == name for a in self.agents.values()):
            raise Err(409, "RESOURCE_CONFLICT", "An Agent with this name already exists.")
        agent = {"id": new_id("agt"), "name": name, "namespaceId": ns_id,
                 "configurationId": body["configurationId"], "executionMode": mode,
                 "harnessAuth": body.get("harnessAuth"), "desiredRuntimeState": "stopped", "status": "active",
                 "credentialSources": body.get("credentialSources", []), "createdAt": NOW}  # fmt: skip
        self.agents[agent["id"]] = agent
        return 201, dict(agent)

    def agt_get(self, _r, _b, ns_id: str, agent_id: str) -> tuple:
        agent = self._in(self.agents, ns_id, agent_id)
        left = self._teardown.get(agent_id)
        if left is not None:  # being deleted: gone after `teardown_gets` GETs
            if left <= 0:
                self.finish_delete(agent_id)
                raise Err(404, "NOT_FOUND", NOT_FOUND)
            self._teardown[agent_id] = left - 1
        return 200, dict(agent)

    def _active(self, ns_id: str, agent_id: str) -> dict:
        agent = self._in(self.agents, ns_id, agent_id)
        if agent["status"] != "active":
            raise Err(409, "RESOURCE_CONFLICT", IN_USE)
        return agent

    def agt_patch(self, _r, body: dict, ns_id: str, agent_id: str) -> tuple:
        self._ns(ns_id, write=True)
        agent = self._active(ns_id, agent_id)
        if set(body) - {"configurationId", "credentialSources", "harnessAuth"}:
            raise bad("unknown field")
        self._bindings(ns_id, body, agent)
        agent.update(body)
        return 200, dict(agent)

    def agt_delete(self, _r, _b, ns_id: str, agent_id: str) -> tuple:
        self._ns(ns_id, write=True)
        agent = self._in(self.agents, ns_id, agent_id)
        if agent["status"] != "deleting":  # a second DELETE answers the same Agent
            self._end_pending(agent_id, STOPPED)
            agent.update(status="deleting", desiredRuntimeState="stopped")
            agent.pop("activeRevisionId", None)
            self.pods.discard(agent_id)
            self._teardown[agent_id] = self.teardown_gets
        return 202, dict(agent)

    def agt_stop(self, _r, _b, ns_id: str, agent_id: str) -> tuple:
        self._ns(ns_id, write=True)
        agent = self._in(self.agents, ns_id, agent_id)
        if agent["status"] == "deleting":
            return 202, dict(agent)
        self._end_pending(agent_id, STOPPED)
        agent["desiredRuntimeState"] = "stopped"
        agent.pop("activeRevisionId", None)
        self.pods.discard(agent_id)
        return 202, dict(agent)

    def agt_deploy(self, _r, body: dict, ns_id: str, agent_id: str) -> tuple:
        self._ns(ns_id, write=True)
        agent = self._active(ns_id, agent_id)
        if agent["executionMode"] == "embedded" and body.get("development") is not True:
            raise bad("Embedded execution requires development: true for this deployment.")
        cfg = self.configurations[agent["configurationId"]]
        self._end_pending(agent_id, SUPERSEDED)  # OCC admits a deploy while one is under way
        rev = new_id("rev")
        self.deployments[rev] = {"deploymentId": rev, "agentId": agent_id, "namespaceId": ns_id,
                                 "status": "queued", "error": None, "progress": None, "cleanup": None,
                                 "warnings": [], "_steps": list(self.deploy_steps),
                                 "_error": self.fail_next_deploy,
                                 "_made": datetime.now(UTC).isoformat(timespec="milliseconds")}  # fmt: skip
        self.fail_next_deploy = None
        agent["desiredRuntimeState"] = "running"  # at admission, and OCC does not take it back on a failure
        self.pods.add(agent_id)
        return 202, {"id": rev, "agentId": agent_id, "configurationId": cfg["id"], "development": True,
                     "configurationGeneration": cfg["generation"], "createdAt": NOW}  # fmt: skip

    def _advance(self, d: dict) -> None:
        if d["status"] not in ("queued", "running"):
            return
        if d["_steps"]:
            d["status"] = d["_steps"].pop(0)
            return
        if d["_error"] is not None:
            d.update(status="failed", error=d["_error"])
            return
        d["status"] = "succeeded"
        agent = self.agents.get(d["agentId"])
        if agent is not None and agent["desiredRuntimeState"] == "running":  # not stopped meanwhile
            agent["activeRevisionId"] = d["deploymentId"]

    def dep_get(self, _r, _b, ns_id: str, agent_id: str, rev: str) -> tuple:
        self._in(self.agents, ns_id, agent_id)
        d = self.deployments.get(rev)
        if d is None or d["agentId"] != agent_id:
            raise Err(404, "NOT_FOUND", NOT_FOUND)
        self._advance(d)
        return 200, {k: v for k, v in d.items() if not k.startswith("_")}

    def rev_list(self, _r, _b, ns_id: str, agent_id: str) -> tuple:
        self._in(self.agents, ns_id, agent_id)
        mine = [d for d in self.deployments.values() if d["agentId"] == agent_id]
        return 200, [{"id": d["deploymentId"], "agentId": agent_id, "namespaceId": ns_id, "revision": n,
                      "createdAt": d["_made"].replace("+00:00", "Z"), "deploymentStatus": d["status"],
                      "deploymentErrorCode": (d["error"] or {}).get("code")}
                     for n, d in reversed(list(enumerate(mine, 1)))]  # fmt: skip

    # ---- chat ----
    def chat(self, request: httpx.Request, body: dict, agent_id: str) -> httpx.Response:
        return answer(self, request, body, agent_id)
