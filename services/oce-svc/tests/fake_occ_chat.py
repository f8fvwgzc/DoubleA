"""Chat chunk builders for FakeOcc.chat_scripts: native Chat Completions SSE, the way OpenClaw streams it.

    fake.chat_scripts[agent_id] = [reply("Hel", "lo"), tool_turn(("issues_get", {"id": "…"})), "data: …"]

Each script is one HTTP answer: a list of events (sent as `data: <json>` lines, then `data: [DONE]`), a raw
SSE string (no `[DONE]` added: use it for cut streams), an `(status, body)` tuple for an error response, or a
callable that gets the request body and returns one of those.
"""

import json
import uuid

import httpx

SLICE = 256  # OpenClaw sends tool-call arguments in slices of this many characters


def chunk(delta: dict, finish_reason: str | None = None) -> dict:
    return {"id": "chatcmpl-fake", "object": "chat.completion.chunk", "created": 0, "model": "openclaw:main",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]}  # fmt: skip


def text(*parts: str) -> list[dict]:
    """One content chunk per part; the first also carries the assistant role."""
    return [
        chunk({"role": "assistant", "content": p} if i == 0 else {"content": p}) for i, p in enumerate(parts)
    ]


def tool_call(name: str, arguments: dict | str, call_id: str | None = None, index: int = 0) -> list[dict]:
    """One tool call: a chunk with id and name, then the JSON arguments in 256-character slices."""
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    call_id = call_id or f"call_{uuid.uuid4().hex[:24]}"
    first = {"index": index, "id": call_id, "type": "function", "function": {"name": name, "arguments": ""}}
    rest = [
        {"index": index, "function": {"arguments": args[i : i + SLICE]}} for i in range(0, len(args), SLICE)
    ]
    return [chunk({"tool_calls": [first]}), *(chunk({"tool_calls": [r]}) for r in rest)]


def finish(reason: str = "stop") -> dict:
    return chunk({}, reason)


def reply(*parts: str, reason: str = "stop") -> list[dict]:
    """A plain answer: the text chunks, then finish_reason `stop` (or `length`)."""
    return [*text(*parts), finish(reason)]


def tool_turn(*calls: tuple, preamble: str | None = None) -> list[dict]:
    """A turn that stops for tools: each call is (name, arguments) or (name, arguments, call_id)."""
    events = text(preamble) if preamble else []
    for i, c in enumerate(calls):
        events += tool_call(c[0], c[1], c[2] if len(c) > 2 else None, index=i)
    return [*events, finish("tool_calls")]


def error(message: str, kind: str = "server_error") -> dict:
    """An error event after HTTP 200, as the native runtime sends it."""
    return {"error": {"message": message, "type": kind}}


def sse(events: list[dict], done: bool = True) -> str:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + ("data: [DONE]\n\n" if done else "")


def answer(fake, request: httpx.Request, body: dict, agent_id: str) -> httpx.Response:
    """FakeOcc's `POST /agents/{id}/chat`: OCC's refusals, then the Agent's next script as one HTTP answer."""
    from .fake_occ import NOT_FOUND, Err, bad  # fake_occ imports this module

    if any(k.lower().startswith("x-openclaw-") for k in request.headers):
        raise bad("Native routing and authority headers are reserved.")
    if not isinstance(body.get("messages"), list):
        raise bad("messages is required")
    if "model" in body and body["model"] != "openclaw":
        raise bad("model must be openclaw")
    user = body.get("user")
    if user is not None and (not isinstance(user, str) or not 1 <= len(user.encode()) <= 128):
        raise bad("The conversation label must contain 1–128 UTF-8 bytes.")
    agent = fake.agents.get(agent_id)
    if agent is None:
        raise Err(404, "NOT_FOUND", NOT_FOUND)
    if not agent.get("activeRevisionId") or agent["desiredRuntimeState"] != "running":
        raise Err(503, "DEPENDENCY_UNAVAILABLE", "The Agent HTTP chat endpoint is unavailable or disabled.")
    scripts = fake.chat_scripts.get(agent_id) or []
    assert scripts, f"FakeOcc: no scripted chat reply left for {agent_id}"
    script = scripts.pop(0)
    if callable(script):
        script = script(body)
    if isinstance(script, tuple):
        status, payload = script
        if isinstance(payload, (dict, list)):
            return httpx.Response(status, json=payload)
        return httpx.Response(status, text=str(payload))
    text_ = script if isinstance(script, str) else sse(script)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=text_.encode())
