"""Model router (R43, R59, plan u5-model-router.md): every run uses a model and effort the workspace admin enabled.

work-svc holds the workspace's OpenAI connection (Organization settings): `secrets.openai_key(workspace_id)` →
{api_key, base_url, models: [{id, efforts, default_effort}], default_model}. Cached 60 s per process.
Not configured → the `.env` fallback (OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_MODELS) when it has a key; else runs
are refused with "configure OpenAI in Organization settings".

work-svc calls `models.sync` when the admin saves or removes the settings (features/model_sync.py): `forget` bumps
the workspace's generation in Redis (`oce:settings-gen:<ws>`), shared by every oce-svc process, so no process uses a
cache or a read from before the change; then the settings are pushed to OpenClaw Enterprise (utils/occ_sync.py).

Runs on OpenClaw Enterprise (runner `oce`) use the DoubleA agent's own OCE Agent (R90): OCC fixes model and effort per
Agent, so they come from the agent (its model and effort, else the workspace default), not from the chat. `route`
asks utils/occ_agents.acquire for that Agent (deployed first when it is stopped); what the run asked for is only
reported (`requested`, `requested_effort`). `release` ends the run's lease on its Agent. Keys never enter prompts,
events or logs (docs/oce.md).
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from doublea_common.jsonrpc import RpcError

from ..config import settings
from . import clients, spaces
from .redis import k, redis
lazy from . import occ_agents, occ_resources

log = logging.getLogger("oce.models")
DEFAULT_BASE_URL = "https://api.openai.com/v1"
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
CACHE_S = 60
NOT_CONFIGURED = -32012
UNAVAILABLE_CODE = (
    -32013
)  # transient: work-svc did not answer, or the settings kept changing (work-svc → 503)
UNAVAILABLE = "could not read this workspace's OpenAI settings (work-svc or Redis did not answer): try again"
_cache: dict[str, tuple[float, dict]] = {}


class ModelError(RpcError):
    def __init__(self, message: str):
        super().__init__(NOT_CONFIGURED, message)


class ModelUnavailable(RpcError):
    def __init__(self, message: str = UNAVAILABLE):
        super().__init__(UNAVAILABLE_CODE, message)


class TooSoon(ModelUnavailable):
    """The agent's last start failed a moment ago (occ_agents.RETRY_FAILED_S), and none was tried for this run:
    it may wait too."""


@dataclass
class Route:
    model: str  # bare id, e.g. gpt-5.6-terra
    effort: str | None  # None = the model has no reasoning setting
    api_key: str
    base_url: str
    requested: str | None = None  # the model asked for, when another one is used
    agent_id: str | None = None  # the agent's OCE Agent (runner oce)
    requested_effort: str | None = None  # the effort asked for, when another one is used
    lease: str | None = None  # the run's in-flight mark on that Agent (release ends it)
    ws_key: str | None = None  # OCE workspace key: the workspace uuid
    agent_key: str | None = None  # the DoubleA agent the OCE Agent belongs to (runner oce)
    revision: str | None = None  # the Agent's active revision (runner oce): a new one is a new OCC session


def _gen_key(workspace_id: str) -> str:
    return k("settings-gen", workspace_id)


async def forget(workspace_id: str) -> None:
    """The settings changed: every oce-svc process drops what it cached or is reading (the shared generation)."""
    _cache.pop(workspace_id, None)
    await redis().incr(_gen_key(workspace_id))


async def generation(workspace_id: str) -> int:
    """The shared settings generation (utils/occ_sync.py checks it before each OCE write)."""
    return int(await redis().get(_gen_key(workspace_id)) or 0)


def _efforts(m: dict) -> list[str]:
    return [e for e in m.get("efforts") or [] if e in EFFORTS]


def env_conf() -> dict:
    """Local fallback in the same shape as `secrets.openai_key`. OPENAI_MODELS: `id[:effort|effort…],…`."""
    s = settings()
    models = []
    for item in [x.strip() for x in s.openai_models.split(",") if x.strip()]:
        mid, _, eff = item.partition(":")
        efforts = [e for e in eff.split("|") if e in EFFORTS] if eff else ["low", "medium", "high"]
        models.append(
            {"id": mid, "efforts": efforts, "default_effort": "medium" if "medium" in efforts else None}
        )
    return {"api_key": s.openai_api_key or None, "base_url": s.openai_base_url or DEFAULT_BASE_URL,
            "models": models, "default_model": models[0]["id"] if models else None, "env": True}  # fmt: skip


async def _read(workspace_id: str) -> dict:
    """The settings as their owner has them: a control namespace's are ours (R91), a workspace's are work-svc's."""
    if (space := await spaces.get(workspace_id)) is not None:
        return spaces.openai_conf(space, env_conf())
    if settings().standalone:
        return {}
    return await clients.work().call("secrets.openai_key", {"workspace_id": workspace_id}) or {}


async def workspace_conf(workspace_id: str | None) -> dict:
    """The workspace's settings with `_gen`, cached CACHE_S while the shared generation is unchanged. work-svc (or
    Redis) not answering → {"unknown": True}, not cached: runs are refused, never moved to the .env key. An answer
    that raced a settings change (another forget) is read again."""
    if workspace_id is None:
        return env_conf()
    try:
        gen = await generation(workspace_id)
        hit = _cache.get(workspace_id)
        if hit and hit[0] > time.monotonic() and hit[1].get("_gen") == gen:
            return hit[1]
        for _ in range(3):
            conf = await _read(workspace_id)
            now = await generation(workspace_id)
            if now == gen:
                break
            gen = now
        else:
            return {"unknown": True}  # the settings kept changing while being read
    except Exception as e:  # noqa: BLE001  (logged without details: they could hold the URL)
        log.warning("reading the OpenAI settings of %s failed: %s", workspace_id, type(e).__name__)
        return {"unknown": True}
    ours = conf.get("api_key") or conf.get("namespace")  # a control namespace took the fallback already
    conf = {**(conf if ours else env_conf()), "_gen": gen}
    _cache[workspace_id] = (time.monotonic() + CACHE_S, conf)
    return conf


def where(conf: dict) -> str:
    """Where a person changes these settings: a control namespace (R91) has no Organization settings."""
    if key := conf.get("namespace"):
        return f"with PUT /v1/namespaces/{key}/openai"
    return "in Organization settings → OpenAI"


def require_key(conf: dict) -> None:
    if conf.get("unknown"):
        raise ModelUnavailable()
    if not conf.get("api_key"):
        raise ModelError(f"OpenAI is not configured: configure OpenAI {where(conf)}")


def pick(conf: dict, want_model: str | None, want_effort: str | None) -> tuple[str, str | None]:
    """The asked model when enabled, else `default_model`. No model asked: the default model at the asked effort.
    A model that is not enabled loses its effort too. Efforts outside the model's list are dropped for its
    default. Never returns a model outside `conf.models`."""
    enabled = {m["id"]: m for m in conf.get("models") or [] if m.get("id")}
    if not enabled:
        raise ModelError(f"no model is enabled: enable one {where(conf)}")
    want = (want_model or "").removeprefix("openai/")
    if want in enabled:
        m = enabled[want]
    else:
        m = enabled.get(conf.get("default_model") or "") or next(iter(enabled.values()))
        if want:  # the asked model is off: its effort means nothing for another model
            want_effort = None
    efforts = _efforts(m)
    if not efforts:
        return m["id"], None
    effort = want_effort if want_effort in efforts else m.get("default_effort")
    return m["id"], effort if effort in efforts else efforts[0]


def bare(model: str | None) -> str | None:
    """A model id without the `openai/` prefix (None for none)."""
    return (model or "").removeprefix("openai/") or None


async def route(workspace_id: str | None, model: str | None, effort: str | None, *, runner: str | None = None,
                lease: str | None = None, on_deploy: Callable | None = None, agent: dict | None = None) -> Route:  # fmt: skip
    """The enabled model and effort for a run (`pick`), with the key and base URL.

    Runner `oce` needs `agent` (the registry row as a dict) and `workspace_id`: the model and effort are the
    agent's, the Route also names its OCE Agent and revision, and `model` / `effort` are only what the run asked
    (reported in `requested` / `requested_effort` when different). on_deploy(model, effort, reason) is called
    when the run waits for a deploy or a free slot; `lease` (default: a new one) marks the run in flight on the
    Agent until `release`."""
    if runner == "oce" and not (agent and agent.get("key") and workspace_id):
        raise ModelUnavailable("this run has no agent in OpenClaw Enterprise: save the agent again")
    conf = await workspace_conf(workspace_id)
    require_key(conf)
    base_url = (conf.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    want = bare(model)
    if runner != "oce":
        mid, eff = pick(conf, model, effort)
        return Route(mid, eff, conf["api_key"], base_url, requested=want if want and want != mid else None)
    r = Route("", None, conf["api_key"], base_url, lease=lease or uuid.uuid4().hex, agent_key=agent["key"],
              ws_key=occ_resources.ws_key(workspace_id))  # fmt: skip
    r.agent_id, r.model, r.effort, r.revision = await occ_agents.acquire(
        r.ws_key, conf, agent, r.lease, on_deploy
    )
    r.requested = want if want and want != r.model else None
    r.requested_effort = effort if effort and effort != r.effort else None
    return r


async def release(route: Route) -> None:
    """The run ended: end its lease on the OCE Agent (no-op without one). Never raises."""
    if not (route and route.agent_id and route.lease):
        return
    try:
        await occ_agents.release(route.agent_id, route.lease)
    except Exception as e:  # noqa: BLE001  (the lease expires on its own)
        log.warning("releasing agent %s: %s", route.agent_id, type(e).__name__)
