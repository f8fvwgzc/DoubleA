"""The model endpoint of sandbox Pods (R91, runners/sandbox.py): `/sandbox/openai/v1/*`.

Codex in a Pod sends its model calls here with its run's own key (the same as for /mcp). oce-svc puts the
namespace's OpenAI key in and passes the stream on, so the key never enters a Pod that runs an agent's commands. The
run's key works only while the run goes on, only in the process that runs it, and only for the calls below.

The agent's commands have that key too, so each request is checked: the run's own model, and nothing that makes OpenAI
itself call an address (hosted tools, remote files), which would be a way out of a sandbox without a network.

They could also send more than this process has memory for, which would end the runs of all namespaces. So one body of
a run is here at a time, until the model endpoint answers, and one body of all runs is parsed at a time.
"""

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from weakref import WeakValueDictionary

from doublea_common import non_agentic
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic_core import from_json, to_json
lazy import httpx

from ..utils import body
from ..utils.redis import k, redis

log = logging.getLogger("oce.model_proxy")
router = APIRouter()
PREFIX = "/sandbox/openai/v1"
CALLS = {("POST", "responses"), ("POST", "responses/compact"), ("GET", "models")}
KEPT = ("content-type", "accept", "openai-beta", "originator", "session_id", "conversation_id", "user-agent",
        "version")  # fmt: skip
MAX_BODY = 32 * 1024 * 1024
MAX_VALUES = 500_000  # in one body; a tool call of Codex and its output are about 40
# What takes memory once JSON is parsed: a list, an object, a value after a comma, and a whole text or key (what is
# in it does not count). `*+` never goes back, so no body takes longer than its size.
VALUE = re.compile(rb'[\[{,]|"[^"\\]*+(?:\\.[^"\\]*+)*+"?', re.S)
PIECE = 64 * 1024
LOCAL = ("function", "custom", "local_shell")  # tools that Codex runs itself
REMOTE = ("image_url", "file_url", "audio_url")  # Codex sends what these hold as data: URLs
TRANSPORT = None  # tests
TURNS: WeakValueDictionary[str, asyncio.Lock] = (
    WeakValueDictionary()
)  # by run id, while calls of the run are here
SCREENING = ThreadPoolExecutor(1, "screening")


def refused(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": "invalid_request_error"}}, status)


def screened(raw: bytes, model: str, search: bool) -> bytes:
    """The request to send on, or ValueError. Not `raw`: another parser may read a doubled key differently."""
    data = parse(raw)
    check(data, model, search)
    return to_json(data)


async def pieces(raw: bytes) -> AsyncIterator[bytes]:
    """The body for httpx: it would keep `bytes` until the end of the answer, which can take minutes."""
    for i in range(0, len(raw), PIECE):
        yield raw[i : i + PIECE]


def crowded(raw: bytes, most: int) -> bool:
    """Has this JSON more than `most` values? One takes far more memory than its text."""
    return next(islice(VALUE.finditer(raw), most, None), None) is not None


def parse(raw: bytes) -> dict:
    """The request, or ValueError with the reason."""
    if crowded(raw, MAX_VALUES):
        raise ValueError("the request has too many values")
    try:
        data = from_json(raw)
    except ValueError:
        raise ValueError("the request is not valid JSON") from None
    if not isinstance(data, dict):
        raise ValueError("the request must be a JSON object")
    return data


def check(data: dict, model: str, search: bool) -> None:
    """ValueError when a sandbox may not send this. `search`: the run's agent has the tool web_search."""
    if data.get("model") != model:
        raise ValueError(f"this run may use the model {model} only")
    # some models get their tools as items of `input` (additional_tools, tool_search_output)
    todo, tools = [data.get("input")], [data.get("tools")]
    while todo:
        part = todo.pop()
        if isinstance(part, list):
            todo += part
        elif isinstance(part, dict):
            tools.append(part.get("tools"))
            todo += [v for key, v in part.items() if key != "tools"]
            if any(isinstance(url := part.get(r), str) and not url.startswith("data:") for r in REMOTE):
                raise ValueError("files and images must be in the request itself, not behind a URL")
    while tools:
        group = tools.pop() or []
        if not isinstance(group, list):
            raise ValueError("tools must be a list")
        for t in group:
            t = t if isinstance(t, dict) else {}
            kind = t.get("type")
            if kind == "namespace":
                tools.append(t.get("tools"))
            elif not (kind in LOCAL or kind == "web_search" and search
                      or kind == "tool_search" and t.get("execution") == "client"):  # fmt: skip
                raise ValueError(f"tools of the type {kind} are not available in a sandbox")


@router.api_route(PREFIX + "/{path:path}", methods=["GET", "POST"], include_in_schema=False)
async def proxy(path: str, request: Request) -> Response:
    from .execute import LIVE  # lazy: execute imports the runners

    if non_agentic():
        return refused(403, "agentic features are disabled (NON_AGENTIC=TRUE)")
    key = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    run_id = await redis().get(k("mcp", key)) if key else None
    ctx = LIVE.get(run_id) if run_id else None
    if ctx is None or ctx.route is None:
        return refused(401, "this run is not going on here")
    if (request.method, path) not in CALLS:
        return refused(404, f"{request.method} /{path} is not available in a sandbox")
    head = {h: request.headers[h] for h in KEPT if h in request.headers}
    head["Authorization"], content = f"Bearer {ctx.route.api_key}", None
    async with TURNS.setdefault(run_id, asyncio.Lock()):
        if request.method == "POST":
            raw = await body.read(request, MAX_BODY)
            if raw is None:
                return refused(413, "the request is too large")
            search = any(t.name == "web_search" for t in ctx.tools)
            try:
                raw = await asyncio.get_running_loop().run_in_executor(
                    SCREENING, screened, raw, ctx.route.model, search
                )
            except ValueError as e:
                return refused(400, str(e))
            head["Content-Length"], content = str(len(raw)), pieces(raw)
        client = httpx.AsyncClient(timeout=httpx.Timeout(60, read=600), transport=TRANSPORT)
        try:
            up = await client.send(client.build_request(
                request.method, f"{ctx.route.base_url.rstrip('/')}/{path}", headers=head, content=content,
                params=dict(request.query_params)), stream=True)  # fmt: skip
        except httpx.HTTPError as e:
            await client.aclose()
            log.warning("model call of run %s: %s", run_id, type(e).__name__)
            return refused(502, "the model endpoint is not reachable")

    async def stream():
        try:
            async for part in up.aiter_raw():
                yield part
        except httpx.HTTPError as e:
            log.warning("model stream of run %s was cut: %s", run_id, type(e).__name__)
        finally:
            await up.aclose()
            await client.aclose()

    out = {h: up.headers[h] for h in ("content-type", "content-encoding", "retry-after", "x-request-id",
                                      "openai-processing-ms") if h in up.headers}  # fmt: skip
    return StreamingResponse(stream(), up.status_code, headers=out)
