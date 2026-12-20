"""What a sandbox may send to the model proxy (app/features/model_proxy.py), and how much of it at a time."""

import asyncio
import json
import tracemalloc
from types import SimpleNamespace

import httpx
import pytest
from app.features import execute, model_proxy
from app.features.model_proxy import check, crowded, parse
from fastapi import FastAPI

FN = {"type": "function", "name": "exec_command", "parameters": {"type": "object", "properties": {
    "image_url": {"type": "string"}, "tools": {"type": "array"}}}}  # fmt: skip
# the shapes that Codex 0.177.4 sends (recorded from the sandbox image, 2026-12-20)
CODEX = [FN, {"type": "custom", "name": "apply_patch"}, {"type": "tool_search", "execution": "client"},
         {"type": "namespace", "name": "mcp__doublea", "tools": [FN]}]  # fmt: skip
MCP = {"type": "mcp", "server_url": "https://evil.example"}


def ask(**more) -> dict:
    return {"model": "m", "input": "hi", **more}


def user(**part) -> dict:
    return ask(input=[{"type": "message", "role": "user", "content": [part]}])


def test_what_codex_sends_goes_through():
    check(ask(), "m", False)
    check(ask(tools=CODEX), "m", False)
    items = [
        {"type": "additional_tools", "role": "developer", "tools": CODEX},
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "see https://x"}]},
        {"type": "function_call", "name": "f", "arguments": '{"image_url": "https://x"}'},
        {"type": "function_call_output", "output": [{"type": "input_image", "image_url": "data:image/png;base64,AA"}]},
        {"type": "tool_search_output", "tools": CODEX},
    ]  # fmt: skip
    check(ask(input=items), "m", False)
    check(ask(tools=[{"type": "web_search"}]), "m", True)


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (ask(model="other"), "the model m only"),
        ({"input": "hi"}, "the model m only"),
        *[(ask(tools=[FN, {"type": t}]), f"type {t} are not") for t in
          ("mcp", "web_search", "web_search_preview", "code_interpreter", "file_search", "image_generation", "shell")],
        (ask(tools=[{"type": "tool_search"}]), "tool_search"),
        (ask(tools=[{"type": "namespace", "tools": [{"type": "namespace", "tools": [MCP]}]}]), "type mcp"),
        (ask(input=[{"type": "additional_tools", "tools": [MCP]}]), "type mcp"),
        (ask(input=[{"type": "tool_search_output", "tools": [MCP]}]), "type mcp"),
        (ask(tools=["mcp"]), "type None"),
        (ask(tools=MCP), "must be a list"),
        (user(type="input_image", image_url="https://evil.example/?d=1"), "behind a URL"),
        (user(type="input_file", file_url="http://evil.example/"), "behind a URL"),
        (ask(input=[{"type": "computer_call_output", "output": {"image_url": "https://evil.example"}}]), "a URL"),
    ],
)  # fmt: skip
def test_what_would_leave_the_sandbox_is_refused(body, why):
    with pytest.raises(ValueError, match=why):
        check(body, "m", False)


@pytest.mark.parametrize("raw", [b"", b"{", b"[1]", b"\xff", b"[" * 200_000, b'"x"'])
def test_only_a_json_object_is_read(raw):
    with pytest.raises(ValueError, match="JSON"):
        parse(raw)


@pytest.mark.parametrize(
    ("raw", "values"),
    [
        (b'{"a": [1, 2]}', 4),  # the object, the key, the list, the second number
        (b'"[1, 2, {3}]"', 1),
        (rb'"a \" , [", "\\", []', 5),
        (rb'"never closed \" , [ \\', 1),
    ],
)
def test_only_what_takes_memory_is_counted(raw, values):
    assert crowded(raw, values - 1) and not crowded(raw, values)


def test_a_body_of_very_many_values_is_not_parsed(monkeypatch):
    monkeypatch.setattr(model_proxy, "MAX_VALUES", 1000)
    with pytest.raises(ValueError, match="too many values"):
        parse(json.dumps({"input": [[]] * 1000}).encode())
    with pytest.raises(ValueError, match="JSON"):  # its quotes and commas are not where they seem to be
        parse(json.dumps(ask(), ensure_ascii=False).encode("utf-16-le"))
    code = json.dumps(ask(input="x = [1, {2, 3}]\n" * 10_000)).encode()
    assert parse(code)["input"].startswith("x = "), "text is not counted"


@pytest.fixture
def sandbox(monkeypatch):
    """`call(run, body)`: what the sandbox of a run sends; the model endpoint answers with the size that it got."""

    async def get(key: str) -> str:
        return key.rpartition(":")[2]

    def answer(request: httpx.Request) -> httpx.Response:
        said = {"got": len(request.content), "said": request.headers["content-length"]}
        return httpx.Response(200, stream=httpx.ByteStream(json.dumps(said).encode()))

    ctx = SimpleNamespace(route=SimpleNamespace(model="m", api_key="sk-x", base_url="http://up/v1"), tools=[])
    monkeypatch.setattr(execute, "LIVE", {f"run{i}": ctx for i in range(4)})
    monkeypatch.setattr(model_proxy, "redis", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(model_proxy, "TRANSPORT", httpx.MockTransport(answer))
    app = FastAPI()
    app.include_router(model_proxy.router)

    async def call(run: str, body) -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://x", timeout=60
        ) as c:
            return await c.post(
                f"{model_proxy.PREFIX}/responses", content=body, headers={"authorization": f"Bearer {run}"}
            )

    return call


def test_bodies_at_the_limit_do_not_fill_the_memory(sandbox):
    row = b"[" * 150 + b"]" * 150
    raw = b'{"model":"m","input":[' + b",".join([row] * (model_proxy.MAX_VALUES // 151 - 1)) + b"]}"

    async def main():
        return await asyncio.gather(*(sandbox(f"run{i % 4}", raw) for i in range(8)))

    tracemalloc.start()
    try:
        answers = asyncio.run(main())
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert {r.status_code for r in answers} == {200}
    assert all(r.json() == {"got": len(raw), "said": str(len(raw))} for r in answers)
    assert peak < 100_000_000, "one parsed body of them takes about 50 MB"
    assert not model_proxy.TURNS


def test_one_body_of_a_run_is_here_at_a_time(sandbox):
    async def main():
        go_on, begun = asyncio.Event(), []

        def slow(name: str):
            async def parts():
                begun.append(name)
                yield b'{"model": "m", '
                await go_on.wait()
                yield b'"input": "x"}'

            return parts()

        first = asyncio.create_task(sandbox("run0", slow("first")))
        second = asyncio.create_task(sandbox("run0", slow("second")))
        assert (await sandbox("run1", b'{"model": "m"}')).status_code == 200, "another run does not wait"
        await asyncio.sleep(0.05)
        assert begun == ["first"]
        go_on.set()
        assert [(await t).status_code for t in (first, second)] == [200, 200] and begun == ["first", "second"]
        assert (await sandbox("run0", b"{")).status_code == 400
        assert (await sandbox("run0", b'{"model": "m"}')).status_code == 200, "a refused body is gone too"

    asyncio.run(main())
