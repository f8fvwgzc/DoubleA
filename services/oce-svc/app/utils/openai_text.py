"""One plain answer from OpenAI with the workspace's own key (R90): the prompt improver.

Why not an OCE Agent: a workspace may have no agent at all, and a deploy takes minutes. Like `web_search`
(features/web_tools.py) this calls `POST {base_url}/responses` directly with the key and model the model router
picked. The key travels only in the Authorization header: no error text and no log line holds it.

Also here: the texts a person gets when OpenAI refuses a key (no credits, wrong key, rate limit). The OCE runner
(runners/oce.py) uses the same ones, so both paths say the same thing.
"""

import logging
from typing import Any

import httpx
from doublea_common.jsonrpc import FORBIDDEN, RpcError

from ..config import settings
from .redact import Redactor

log = logging.getLogger("oce.openai_text")

UNAVAILABLE_CODE = -32013  # work-svc answers 503
MAX_OUTPUT_TOKENS = 6000  # a profile is short; reasoning tokens count too
MAX_MESSAGE = 300
OFF = "agentic features are off (NON_AGENTIC=TRUE)"
CREDITS = (
    "OpenAI says this workspace's key has no credits left: add credits at platform.openai.com (Billing), "
    "then try again"
)
WRONG_KEY = "OpenAI refused the key: save a working one (in DoubleA: Organization settings → OpenAI)"
RATE_LIMITED = "OpenAI is rate-limiting this workspace's key: slow down and try again in a minute"
NOT_REACHABLE = "OpenAI is not reachable right now: try again"
TOO_SLOW = "OpenAI did not answer in time: try again"
NO_TEXT = "OpenAI returned no text: try again"
BILLING = ("billing", "insufficient_quota", "credit", "current quota")
KEY = ("invalid_api_key", "incorrect api key", "invalid api key")
RATE = ("rate_limit", "rate limit", "too many requests")
EFFORT = "{model} does not take the effort '{effort}'.{takes} In Organization settings → Models agents may use, untick '{effort}' for this model, pick another effort and save"
_transport: Any = None  # tests: an httpx.MockTransport


def problem(status: int, text: str) -> str | None:
    """OpenAI's refusal in words a person can act on: no credits, a wrong key, a rate limit. None: another error.
    No credits is checked first: OpenAI sends it as a 429 too."""
    low = text.lower()
    if any(w in low for w in BILLING):
        return CREDITS
    if any(w in low for w in KEY):
        return WRONG_KEY
    if status == 429 or any(w in low for w in RATE):
        return RATE_LIMITED
    return None


def wrong_effort(r: httpx.Response, model: str, effort: str | None) -> str | None:
    """OpenAI's 400 for a reasoning effort this model does not take → what the admin should change. Models differ
    (gpt-6-luna has no `minimal`), and only a request tells: work-svc checks at save, this is for older settings.
    """
    try:
        err = r.json().get("error")
    except ValueError, AttributeError:
        return None
    if r.status_code != 400 or not isinstance(err, dict) or err.get("param") != "reasoning.effort":
        return None
    tail = str(err.get("message") or "").split("Supported values are:", 1)
    names = [w.strip(" '.") for w in tail[1].replace(" and ", " ").split(",")] if len(tail) == 2 else []
    names = [n for n in names if n.isalpha()]
    takes = f" It takes: {', '.join(names)}." if names else ""
    return EFFORT.format(model=model, effort=effort or "", takes=takes)


def _error_text(r: httpx.Response) -> str:
    """`code type message` of OpenAI's error body (or the raw body), for `problem` and the fallback text."""
    try:
        err = r.json().get("error")
    except ValueError, AttributeError:
        return r.text[:2000]
    if isinstance(err, dict):
        return " ".join(str(err[f]) for f in ("code", "type", "message") if err.get(f))
    return str(err or "")


def _answer(data: Any) -> str:
    """The text of a Responses API answer (every `output_text` part of every message item)."""
    parts: list[str] = []
    for item in (data.get("output") or []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and item.get("type") == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "output_text":
                    parts.append(str(part.get("text") or ""))
    return "".join(parts)


def _fail(message: str) -> RpcError:
    return RpcError(UNAVAILABLE_CODE, message)


async def respond(route: Any, instructions: str, text: str, timeout_s: int = 120) -> str:
    """One answer without tools or session. `route` is a utils/models.Route (model, effort, api_key, base_url).
    Failures → RpcError -32013 (work-svc: 503) with a text a person can act on; the key is never in it."""
    if settings().non_agentic:
        raise RpcError(FORBIDDEN, OFF)
    body: dict[str, Any] = {"model": route.model, "instructions": instructions, "input": text,
                            "max_output_tokens": MAX_OUTPUT_TOKENS, "store": False}  # fmt: skip
    if route.effort:  # the router only returns efforts the admin enabled for this model
        body["reasoning"] = {"effort": route.effort}
    try:
        async with httpx.AsyncClient(timeout=timeout_s, transport=_transport) as http:
            r = await http.post(
                f"{route.base_url}/responses", json=body, headers={"Authorization": f"Bearer {route.api_key}"}
            )
    except httpx.TimeoutException:
        raise _fail(TOO_SLOW) from None
    except httpx.HTTPError as e:
        log.warning("openai text: transport error %s", type(e).__name__)
        raise _fail(NOT_REACHABLE) from None
    if r.status_code != 200:
        log.warning("openai text: upstream status %s", r.status_code)
        raw = _error_text(r)
        said = wrong_effort(r, route.model, route.effort) or problem(r.status_code, raw)
        said = said or (WRONG_KEY if r.status_code == 401 else None)
        clean = Redactor([route.api_key]).text(raw)[:MAX_MESSAGE]
        raise _fail(said or f"OpenAI answered {r.status_code}: {clean or 'no message'}")
    try:
        answer = _answer(r.json())
    except ValueError:
        raise _fail("OpenAI did not answer with JSON: check the base URL in Organization settings") from None
    if not answer.strip():
        raise _fail(NO_TEXT)
    return answer
