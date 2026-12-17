"""OpenAI connection for a workspace (R59): base URL + key, the model catalog, the admin's model choice.

Stored as one encrypted JSON (`workspace_secrets`, kind `openai_api_key`):
{api_key, base_url, catalog: [{id, created, owned_by}], fetched_at, models: [{id, efforts, default_effort}],
 default_model}. Older rows hold only the key as a plain string. The key is never logged or returned.
"""

import asyncio
import contextlib
import ipaddress
import json
import re
import time
from urllib.parse import urlparse

lazy import httpx

DEFAULT_BASE_URL = "https://api.openai.com/v1"
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
RECENT_DAYS = 90
# Not chat / reasoning models: never offered to agents.
SKIP = ("embedding", "tts", "whisper", "transcribe", "dall-e", "image", "moderation", "audio", "realtime",
        "davinci", "babbage", "sora")  # fmt: skip


class OpenAIError(Exception):
    pass


def check_base_url(url: str) -> str:
    """https only; plain http only for a local server (dev). No credentials or query in the URL."""
    u = urlparse(url.strip())
    if not u.hostname or u.username or u.password or u.query or u.fragment:
        raise OpenAIError("base URL must look like https://api.openai.com/v1")
    local = u.hostname == "localhost" or u.hostname.endswith(".localhost")
    with contextlib.suppress(ValueError):
        local = local or ipaddress.ip_address(u.hostname).is_loopback
    if u.scheme != "https" and not (u.scheme == "http" and local):
        raise OpenAIError("base URL must use https (http is allowed only for localhost)")
    return url.strip().rstrip("/")


async def list_models(base_url: str, api_key: str) -> list[dict]:
    """GET {base_url}/models with the key. → chat-capable models, newest first. Raises OpenAIError."""
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
    except httpx.HTTPError as e:
        raise OpenAIError(f"cannot reach {urlparse(base_url).hostname}") from e
    if r.status_code in (401, 403):
        raise OpenAIError("the API key was rejected")
    if r.status_code >= 400:
        raise OpenAIError(f"listing models failed: the server answered {r.status_code}")
    try:
        data = r.json()["data"]
    except (ValueError, KeyError, TypeError) as e:
        raise OpenAIError("the server did not answer like the OpenAI models API") from e
    out = [
        {"id": str(m["id"]), "created": int(m.get("created") or 0), "owned_by": m.get("owned_by")}
        for m in data
        if isinstance(m, dict) and m.get("id") and not any(s in str(m["id"]).lower() for s in SKIP)
    ]
    return sorted(out, key=lambda m: (-m["created"], m["id"]))


def recent(catalog: list[dict], days: int = RECENT_DAYS, now: float | None = None) -> list[dict]:
    cut = (now or time.time()) - days * 86400
    return [m for m in catalog if m["created"] >= cut]


def load(raw: str | None) -> dict:
    """Decrypted secret → settings dict (empty when unset). Accepts the old plain-key rows."""
    if not raw:
        return {}
    return normal(json.loads(raw) if raw.lstrip().startswith("{") else {"api_key": raw})


def normal(d: dict) -> dict:
    return {
        "base_url": DEFAULT_BASE_URL,
        "catalog": [],
        "models": [],
        "default_model": None,
        "fetched_at": None,
        **d,
    }


def choose(d: dict, models: list[dict], default_model: str | None) -> dict:
    """Validate the admin's choice against the catalog. Raises OpenAIError with what is wrong."""
    known = {m["id"] for m in d.get("catalog", [])}
    seen, out = set(), []
    for m in models:
        if m["id"] not in known:
            raise OpenAIError(f"{m['id']} is not in the model list; refresh the list first")
        if m["id"] in seen:
            continue
        efforts = [e for e in EFFORTS if e in set(m.get("efforts") or [])]
        if (de := m.get("default_effort")) and de not in efforts:
            raise OpenAIError(f"{m['id']}: the default effort must be one of its efforts")
        seen.add(m["id"])
        out.append(
            {"id": m["id"], "efforts": efforts, "default_effort": de or (efforts[0] if efforts else None)}
        )
    if out and default_model not in seen:
        raise OpenAIError("pick a default model among the enabled ones")
    return {**d, "models": out, "default_model": default_model if out else None}


_QUOTED = re.compile(r"'([a-z_]+)'")


def refused_effort(status: int, body: object) -> list[str] | None:
    """OpenAI's 400 for a reasoning effort the model does not take → the efforts it does take (as far as the
    message names them). None: any other answer."""
    err = body.get("error") if isinstance(body, dict) else None
    if status != 400 or not isinstance(err, dict) or err.get("param") != "reasoning.effort":
        return None
    tail = str(err.get("message") or "").split("Supported values are:", 1)
    return [e for e in _QUOTED.findall(tail[1]) if e in EFFORTS] if len(tail) == 2 else []


async def _takes(
    http: object, base_url: str, api_key: str, model: str, effort: str
) -> list[str] | None | bool:
    """One tiny request at this effort. → the efforts the model takes when it refuses this one, True when the
    provider took it (an answer, or no credits: OpenAI checks the effort first), None when nothing is known.
    """
    body = {
        "model": model,
        "input": "ok",
        "max_output_tokens": 16,
        "store": False,
        "reasoning": {"effort": effort},
    }
    try:
        r = await http.post(
            f"{base_url}/responses", json=body, headers={"Authorization": f"Bearer {api_key}"}
        )
        data = r.json()
    except httpx.HTTPError, ValueError:
        return None
    if (takes := refused_effort(r.status_code, data)) is not None:
        return takes
    return True if r.status_code in (200, 429) else None


async def check_efforts(d: dict, transport: object = None) -> dict:
    """Ask the provider about every enabled (model, effort) not checked before; → `d` with `efforts_ok` updated.
    Raises OpenAIError naming an effort the model does not take (gpt-6-luna has no `minimal`, older models no
    `max`: the models API does not say, only a request does). Anything else (no /responses route, an outage, a
    timeout) is not this check's business and never blocks the save. Cost: one 16-token answer per new pair.
    """
    ok = {m: list(e) for m, e in (d.get("efforts_ok") or {}).items()}
    todo = [(m["id"], e) for m in d.get("models", []) for e in m["efforts"] if e not in ok.get(m["id"], [])]
    if not todo or not d.get("api_key"):
        return d
    async with httpx.AsyncClient(timeout=20, transport=transport) as http:
        got = await asyncio.gather(*(_takes(http, d["base_url"], d["api_key"], m, e) for m, e in todo))
    for (model, effort), res in zip(todo, got, strict=True):
        if isinstance(res, list):
            takes = f" It takes: {', '.join(res)}." if res else ""
            raise OpenAIError(
                f"{model} does not take the effort '{effort}'.{takes} Untick '{effort}' for this model"
            )
        if res is True:
            ok.setdefault(model, []).append(effort)
    return {**d, "efforts_ok": ok}


def keep_valid(d: dict) -> dict:
    """After the catalog changed: drop enabled models that are gone."""
    known = {m["id"] for m in d["catalog"]}
    models = [m for m in d["models"] if m["id"] in known]
    default = d["default_model"] if any(m["id"] == d["default_model"] for m in models) else None
    return {**d, "models": models, "default_model": default or (models[0]["id"] if models else None)}
