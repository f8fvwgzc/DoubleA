"""Pure builders for what oce-svc makes in OpenClaw Enterprise (R90, docs/oce.md): names, an agent's Configuration
values, fingerprints, and readable texts for failed deploys. No I/O here.

Every active DoubleA agent is one Configuration + one Agent in its workspace's Namespace. OCC fixes model and
effort per Agent revision, so both belong to the agent. The values never hold a key: the provider reads
`${OCE_MODEL_API_KEY}`, which OCC fills from the workspace's Credential Source at deploy time.
"""

import hashlib
import json
import re
import uuid

from .redact import text as redact

KEY_REF = "${OCE_MODEL_API_KEY}"
PROVIDER = (
    "dw"  # a custom provider id: Embedded gives it OCE_MODEL_API_KEY ("openai" would use OCC's default URL)
)
DEFAULT_BASE_URL = "https://api.openai.com/v1"
# OpenClaw's own tools are off: Embedded tools could read OCE_MODEL_API_KEY. DoubleA's tools are client tools.
TOOLS = {"profile": "minimal",
         "deny": ["group:runtime", "gateway", "browser", "canvas", "nodes", "cron", "sessions_spawn",
                  "sessions_send", "web_search", "web_fetch"],
         "exec": {"security": "deny"}}  # fmt: skip
BILLING = ("OpenAI says the account behind this workspace's key has no credits left. Add credits at "
           "platform.openai.com (Billing), or save a key from an account that has credits, then try again")  # fmt: skip
# OCC_URL and OCC_API_KEY are read once per process, so a new key needs a full stop and start.
OCC_KEY = "OpenClaw Enterprise refused OCC_API_KEY: run make oce-key, then stop and start oce-svc (make oce)"
# The `$` of every reference the OpenClaw runtime substitutes in a configuration string before it validates:
# `${NAME}` and `${NAME:-fallback}`, uppercase names (.data/oce/src/packages/occ/src/environment-references.ts).
ENV_REF = re.compile(r"\$(?=\{[A-Z_][A-Z0-9_]*(?::-[^${}]*)?\})")


def ws_key(workspace_id: str) -> str:
    """The workspace uuid, normalized. Anything else raises ValueError (None and the old `env` too: every
    workspace has its own Namespace now, also when it runs on the `.env` key)."""
    return str(uuid.UUID(str(workspace_id)))


def namespace_name(key: str) -> str:
    """`dw-<32 hex>` per workspace."""
    return "dw-" + uuid.UUID(key).hex


def ws_of_namespace(name: str) -> str | None:
    """The workspace a `dw-*` Namespace name belongs to (None: not one of ours, `dw-env` included). A name may end
    in `-<n>`: OCC keeps the name of a deleted Namespace reserved, so a lost one is made again under the next.
    """
    if re.fullmatch(r"dw-[0-9a-f]{32}(-[0-9]+)?", name or ""):
        return str(uuid.UUID(name[3:35]))
    return None


def agent_name(key: str) -> str:
    """The Agent's name in OCE is the agent key: OCC cannot rename an Agent, and the key never changes."""
    return key


def literal(text: str) -> str:
    """Text a person or a model wrote, safe as a configuration string: every `${NAME}` the runtime would replace
    with an environment variable (the OpenAI key is one) becomes `$${NAME}`, which the runtime shows as `${NAME}`
    and never resolves. Text the runtime does not substitute stays as written."""
    return ENV_REF.sub("$$", text)


def agent_values(
    *, name: str, description: str, model: str, effort: str | None, base_url: str | None
) -> dict:
    """The native OpenClaw configuration of one agent (Embedded execution).

    One provider (`dw`), one model, one Gateway target: `agents.entries.main` with the agent's display name and
    description (what the OCE Console shows; both go through `literal`, so no `${NAME}` in them reaches the
    runtime's environment; the description is left out when empty and cut at 500). With an
    effort the model reasons at that effort (`thinkingDefault`; effort `none` is OpenClaw's `off`, mapped back to
    OpenAI's `none`); a model without efforts gets no reasoning settings at all. `utilityModel ""` stops recap
    calls; `skipBootstrap` skips the workspace bootstrap files. The prompt, skills and tools are not here: they
    travel with each chat request.
    """
    ref = f"{PROVIDER}/{model}"
    row: dict = {"id": model, "name": model}
    defaults: dict = {"model": {"primary": ref}, "models": {ref: {"agentRuntime": {"id": "openclaw"}}},
                      "modelPolicy": {"allow": [ref]}, "utilityModel": "", "skipBootstrap": True}  # fmt: skip
    if effort:
        row |= {"reasoning": True,
                "compat": {"supportedReasoningEfforts": [effort], "reasoningEffortMap": {"off": "none"}}}  # fmt: skip
        defaults["thinkingDefault"] = "off" if effort == "none" else effort
    provider = {"api": "openai-responses", "baseUrl": (base_url or DEFAULT_BASE_URL).rstrip("/"),
                "apiKey": KEY_REF, "models": [row]}  # fmt: skip
    main: dict = {"identity": {"name": literal(name)}}
    if description:
        main["description"] = literal(description)[:500]
    return {"gateway": {"mode": "local", "bind": "lan", "http": {"endpoints": {"chatCompletions": {"enabled": True}}}},
            "models": {"providers": {PROVIDER: provider}},
            "agents": {"defaults": defaults, "entries": {"main": main}},
            "tools": json.loads(json.dumps(TOOLS))}  # fmt: skip


def key_fp(key: str, base_url: str | None) -> str:
    """Tells that the key (or where it is sent) changed, without storing it."""
    return hashlib.sha256(f"{key}|{(base_url or DEFAULT_BASE_URL).rstrip('/')}".encode()).hexdigest()[:16]


def conf_fp(values: dict) -> str:
    """sha256 of the canonical JSON of Configuration values."""
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def deploy_fp(conf: str, key: str | None) -> str:
    """What a deploy puts in the runtime: these values with this key. Another fp → the running revision is stale."""
    return f"{conf[:32]}:{key or '-'}"


def error_of(err: dict | None) -> dict:
    """OCC's deployment error → {code, message, detail} (detail: the startup check's cause, e.g. billing)."""
    err = err if isinstance(err, dict) else {}
    failure = (err.get("data") or {}).get("runtimeFailure") or {}
    detail = (failure.get("cause") or {}).get("detail") or failure.get("code")
    return {"code": str(err.get("code") or "DEPLOY_FAILED")[:64],
            "message": redact(str(err.get("message") or "the deploy failed"))[:500],
            "detail": str(detail)[:64] if detail else None}  # fmt: skip


def reason(error: dict | None, name: str, model: str) -> str:
    """Why the agent `name` (on `model`) cannot run, for the person who started the run."""
    e = error or {}
    code, detail = str(e.get("code") or ""), str(e.get("detail") or "")
    if detail == "billing":
        return BILLING
    if detail == "rate_limit":
        return "OpenAI is rate-limiting this workspace's key: try again in a minute"
    if detail == "no_model":
        return f"the OpenAI key cannot use {model}: choose another model for {name}, or enable it for the key"
    if code == "UNAUTHENTICATED":  # OCC's own 401: its service key, not the OpenAI key
        return OCC_KEY
    if code == "FORBIDDEN":
        return "OpenClaw Enterprise does not let OCC_API_KEY deploy this agent: the key needs operate on the Agent"
    if "AUTHENTICATION" in code.upper() or "AUTHENTICATION" in detail.upper():
        return "OpenAI refused the key: save a working one (in DoubleA: Organization settings → OpenAI)"
    if (
        code == "RUNTIME_MODEL_PROBE_TIMEOUT"
    ):  # OCC's network policy: its agents reach public addresses on 443 only
        return f"{name} could not start: OpenAI did not answer it. OpenClaw Enterprise reaches a base URL only when it is public, on port 443"
    if code == "NOT_CONNECTED":
        return str(e.get("message") or "OpenClaw Enterprise is not reachable")
    return (
        f"{name} could not start in OpenClaw Enterprise ({code}{': ' + detail if detail else ''}): try again"
    )
