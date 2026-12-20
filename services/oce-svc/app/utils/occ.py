"""OpenClaw Enterprise control plane (OCC) client: one httpx client, the envelope, errors, chat SSE (R88).

oce-svc talks to OCC only through here: `x-api-key: OCC_API_KEY` on every call, JSON in, the `{data, meta}`
envelope unwrapped, any other status raised as OccError from `{error: {code, message}, meta: {requestId}}`.
`chat` streams `POST /agents/{id}/chat` (native OpenAI Chat Completions SSE). Nothing is retried here: a chat
turn is never sent twice, and callers decide what a failed write means. Keys never reach messages or logs
(only the x-api-key header and the Credential Source `secret` field carry one); a caller that knows another secret
the answer could echo (the workspace's model key on a chat) passes it as `secrets`. NON_AGENTIC=TRUE fails every
call before any I/O.

OCC_URL and OCC_API_KEY are read once per process, and `uvicorn --reload` children inherit them: after
`make oce-key` oce-svc must be stopped and started. Every text that reports a refused key says so (RESTART).
Docs: docs/oce.md; plan: aidlc-docs/construction/plans/r88-openclaw-enterprise.md (step 3).
"""

import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

lazy import httpx

from ..config import settings
from .redact import Redactor

log = logging.getLogger("oce.occ")

NOT_REACHABLE = "OpenClaw Enterprise is not reachable: try again in a minute (development: make oce-up)"
RESTART = "then stop and start oce-svc"  # a new key in .env reaches a running process only this way
NOT_CONFIGURED = f"OpenClaw Enterprise is not configured: OCC_URL and OCC_API_KEY (make oce-key, {RESTART})"
KEY_REFUSED = f"OCC_API_KEY refused (make oce-key, {RESTART})"
OFF = "OpenClaw Enterprise is off (NON_AGENTIC=TRUE)"
STREAM_CUT = "the reply was cut off (agent redeployed or OCC deadline): send it again"
TEST_URL, TEST_KEY = "http://occ.test", "occ-test-key-0000"  # use_transport defaults: never the real key
MAX_MESSAGE = 1000
_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")
# Fallback codes when a response has no OCC envelope (a native runtime error or a proxy page).
CODES = {400: "INVALID_REQUEST", 401: "UNAUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND",
         408: "REQUEST_TIMEOUT", 409: "RESOURCE_CONFLICT", 413: "PAYLOAD_TOO_LARGE",
         415: "UNSUPPORTED_MEDIA_TYPE", 429: "RATE_LIMITED", 500: "INTERNAL_ERROR", 501: "NOT_IMPLEMENTED",
         502: "BAD_GATEWAY", 503: "DEPENDENCY_UNAVAILABLE", 504: "GATEWAY_TIMEOUT"}  # fmt: skip


class OccError(Exception):
    """An OCC answer other than 2xx. `message` is OCC's fixed text (or the native one, redacted): no key."""

    def __init__(self, status: int, code: str, message: str, request_id: str | None = None):
        super().__init__(status, code, message, request_id)
        self.status, self.code, self.message, self.request_id = status, code, message, request_id

    def __str__(self) -> str:
        return f"OCC {self.status} {self.code}: {self.message}"


class NotConnected(OccError):
    """No OCC to talk to: not configured, not reachable, or NON_AGENTIC. str() is the message alone."""

    def __init__(self, message: str = NOT_REACHABLE):
        super().__init__(0, "NOT_CONNECTED", message)

    def __str__(self) -> str:
        return self.message


def _timeout(read: float, connect: float = 10.0) -> httpx.Timeout:
    return httpx.Timeout(30.0, connect=connect, read=read)


class Occ:
    """One OCC Installation. Holds one httpx.AsyncClient, opened on first use."""

    def __init__(self, url: str, api_key: str, transport: Any = None, *, guard: bool = True):
        self.url = url.rstrip("/")
        self.configured = bool(url and api_key)
        self._key = api_key
        self._transport = transport
        self._guard = guard  # NON_AGENTIC check; off only for a test transport (it never leaves the process)
        self._http: httpx.AsyncClient | None = None

    def __repr__(self) -> str:
        return f"Occ({self.url!r}, configured={self.configured})"

    def _open(self) -> httpx.AsyncClient:
        if self._guard and settings().non_agentic:
            raise NotConnected(OFF)
        if not self.configured:
            raise NotConnected(NOT_CONFIGURED)
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.url, headers={"x-api-key": self._key},
                                           timeout=_timeout(30.0), transport=self._transport)  # fmt: skip
        return self._http

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def _clean(self, text: str, secrets: tuple[Any, ...] = ()) -> str:
        """OCC's own messages are fixed safe text; native ones may echo anything: mask keys, cap the size."""
        keys = [self._key, *(v for v in secrets if isinstance(v, str))]
        return Redactor(keys).text(str(text))[:MAX_MESSAGE] or "no message"

    def _error(self, r: httpx.Response, secrets: tuple[Any, ...] = ()) -> OccError:
        try:
            doc = r.json()
        except ValueError:
            doc = None
        code = message = request_id = None
        if isinstance(doc, dict):
            err = doc.get("error")
            if isinstance(err, dict):
                code, message = err.get("code") or err.get("type"), err.get("message")
            elif isinstance(err, str):
                message = err
            meta = doc.get("meta")
            request_id = meta.get("requestId") if isinstance(meta, dict) else None
        code = self._clean(str(code or CODES.get(r.status_code) or f"HTTP_{r.status_code}"), secrets)[:64]
        message = self._clean(message or r.reason_phrase or f"HTTP {r.status_code}", secrets)
        e = OccError(r.status_code, code, message, request_id if isinstance(request_id, str) else None)
        # 404/409 are normal answers for sync (gone, still referenced); the rest is worth a warning.
        level = logging.INFO if r.status_code in (404, 409) else logging.WARNING
        log.log(
            level,
            "OCC %s %s → %s %s (%s)",
            r.request.method,
            r.request.url.path,
            e.status,
            e.code,
            e.request_id,
        )
        return e

    async def request(self, method: str, path: str, body: Any = None) -> Any:
        """One OCC call. Returns the unwrapped `data` (None for 204 or an empty body); raises OccError."""
        http = self._open()
        try:
            if body is None:  # no body at all: OCC refuses `{}` where it takes none (stop)
                r = await http.request(method, path)
            else:
                r = await http.request(method, path, json=body)
        except httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol:
            raise NotConnected() from None
        except httpx.TimeoutException:
            raise OccError(504, "TIMEOUT", "OpenClaw Enterprise did not answer in time") from None
        except httpx.TransportError:
            raise OccError(502, "CONNECTION_LOST", "the connection to OpenClaw Enterprise was lost") from None
        if not 200 <= r.status_code < 300:
            raise self._error(r, (body.get("secret"),) if isinstance(body, dict) else ())
        if r.status_code == 204 or not r.content:
            return None
        try:
            doc = r.json()
        except ValueError:
            raise OccError(502, "BAD_RESPONSE", "OCC_URL did not answer like OpenClaw Enterprise") from None
        return doc["data"] if isinstance(doc, dict) and "data" in doc else doc

    async def raw(self, method: str, path: str, *, query: str = "", body: bytes = b"") -> httpx.Response:
        """One OCC call with OCC's own answer, for the admin's pass-through (control/oce.py). Only the body and the
        query come from the caller, no header."""
        http = self._open()
        head = {"Content-Type": "application/json"} if body else {}
        try:
            return await http.request(method, path + (f"?{query}" if query else ""), content=body or None,
                                      headers=head, timeout=_timeout(630.0))  # fmt: skip
        except httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol:
            raise NotConnected() from None
        except httpx.TimeoutException:
            raise OccError(504, "TIMEOUT", "OpenClaw Enterprise did not answer in time") from None
        except httpx.TransportError:
            raise OccError(502, "CONNECTION_LOST", "the connection to OpenClaw Enterprise was lost") from None

    async def get(self, path: str) -> Any:
        return await self.request("GET", path)

    async def post(self, path: str, body: Any = None) -> Any:
        return await self.request("POST", path, body)

    async def patch(self, path: str, body: Any) -> Any:
        return await self.request("PATCH", path, body)

    async def delete(self, path: str) -> Any:
        return await self.request("DELETE", path)

    async def chat(self, agent_id: str, body: dict, secrets: tuple[Any, ...] = ()) -> AsyncIterator[dict]:
        """Stream one Agent turn: yields each SSE `data:` JSON object until `[DONE]`.

        The body goes as is (stream forced on): no model, no x-openclaw-* headers, no query (OCC refuses
        them). Non-200 → OccError from the envelope; an `{"error": …}` event → OccError(200, "AGENT_ERROR");
        closed without `[DONE]` → OccError(502, "STREAM_CUT"). Closing the iterator cancels the request.
        `secrets`: values masked in every error text of this call (the workspace's model key: OCC passes native
        runtime errors through here, and a provider may echo the key it was given).
        """
        if not _ID.fullmatch(agent_id or ""):
            raise OccError(400, "INVALID_REQUEST", "not an OCC Agent id")
        http = self._open()
        try:
            async with http.stream("POST", f"/agents/{agent_id}/chat", json={**body, "stream": True},
                                   timeout=_timeout(660.0)) as r:  # fmt: skip
                if r.status_code != 200:
                    await r.aread()
                    raise self._error(r, secrets)
                async for data in _sse(r.aiter_lines()):
                    if data == "[DONE]":
                        return
                    try:
                        event = json.loads(data)
                    except ValueError:
                        log.warning(
                            "OCC chat: an SSE event that is not JSON was skipped (%d bytes)", len(data)
                        )
                        continue
                    if isinstance(event, dict) and event.get("error"):
                        raise OccError(200, "AGENT_ERROR", self._native(event["error"], secrets))
                    if isinstance(event, dict):
                        yield event
        except httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol:
            raise NotConnected() from None
        except httpx.TimeoutException:
            raise OccError(504, "TIMEOUT", "the agent did not answer in time: send it again") from None
        except httpx.TransportError:
            raise OccError(502, "STREAM_CUT", STREAM_CUT) from None
        raise OccError(502, "STREAM_CUT", STREAM_CUT)

    def _native(self, err: Any, secrets: tuple[Any, ...] = ()) -> str:
        if isinstance(err, dict):
            text = err.get("message") or err.get("type") or err.get("code") or "the agent failed"
            return self._clean(text, secrets)
        return self._clean(err if isinstance(err, str) else "the agent failed", secrets)

    async def health(self) -> dict:
        """GET /installation (5 s) → {"ok": True, "installation_id"} or {"ok": False, "error"}. No raise."""
        try:
            http = self._open()
        except NotConnected as e:
            return {"ok": False, "error": "not configured" if e.message == NOT_CONFIGURED else e.message}
        try:
            r = await http.get("/installation", timeout=_timeout(5.0, connect=5.0))
        except httpx.HTTPError:
            return {"ok": False, "error": "unreachable (make oce-up)"}
        if r.status_code == 401:
            return {"ok": False, "error": KEY_REFUSED}
        if r.status_code != 200:
            return {"ok": False, "error": f"HTTP {r.status_code}"}
        try:
            data = r.json().get("data") or {}
            installation_id = data["id"]
        except ValueError, AttributeError, KeyError, TypeError:
            return {"ok": False, "error": "unexpected answer (is OCC_URL right?)"}
        return {"ok": True, "installation_id": installation_id}


async def _sse(lines: AsyncIterator[str]) -> AsyncIterator[str]:
    """Server-sent events → each event's data (multi-line data joined); a last event without its blank line
    still counts."""
    buf: list[str] = []
    async for line in lines:
        if not line:
            if buf:
                yield "\n".join(buf)
                buf = []
            continue
        field, _, value = line.partition(":")
        if field == "data":
            buf.append(value[1:] if value.startswith(" ") else value)
    if buf:
        yield "\n".join(buf)


_client: Occ | None = None
_test: tuple[Any, str, str] | None = None  # (transport, url, key) from use_transport


def client() -> Occ:
    """The process's OCC client. The settings are read once: after `make oce-key` stop and start oce-svc."""
    global _client
    if _client is None:
        if _test is not None:
            _client = Occ(_test[1], _test[2], _test[0], guard=False)
        else:
            s = settings()
            _client = Occ(s.occ_url, s.occ_api_key)
    return _client


def use_transport(transport: Any, *, url: str = TEST_URL, api_key: str = TEST_KEY) -> None:
    """Tests: every call goes through `transport` (httpx.MockTransport) with a test URL and key; None restores
    the real settings. Resets the cached client either way."""
    global _client, _test
    _client = None
    _test = None if transport is None else (transport, url, api_key)


async def close() -> None:
    """Lifespan shutdown: close the cached client's connections."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None
