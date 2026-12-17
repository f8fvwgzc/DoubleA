"""R82 chat turns: approval mode stays inside Cedar, the SSE frames, voice, and NON_AGENTIC on every new route."""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.db import get_db
from app.features import (
    agent_chats,
    agent_models,
    agent_runs,
    agent_skills,
    agentic,
    agents,
    chat_turn,
    voice,
)
from app.middleware.principal import current
from app.schemas import ChatIn, RealtimeIn
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

WS, ME = uuid.uuid4(), uuid.uuid4()
P = NS(user_id=ME, workspace_id=WS)
KEY = "sk-test-0123456789abcdef"


class Db:
    def __init__(self) -> None:
        self.added = []

    def add(self, row) -> None:
        self.added.append(row)

    async def flush(self) -> None: ...


@pytest.fixture
def ws(monkeypatch):
    async def in_ws(*_):
        return WS

    monkeypatch.setattr(agents, "in_workspace", in_ws)


# ---------- approval: "auto" never widens what Cedar allows ----------
def test_auto_approval_sends_the_same_cedar_rules_as_ask(ws, monkeypatch):
    sent = []

    async def ok(*_):
        return NS(id=uuid.uuid4())

    async def rules_for(*_):
        return {"actions": ["comment.create"], "tools_allow": ["context_read"]}

    async def oce(method, params):
        sent.append(params)
        return {"run_id": params["run_id"], "number": len(sent)}

    for name, fn in (("find", ok), ("as_principal", ok), ("rules_for", rules_for), ("oce", oce)):
        monkeypatch.setattr(agents, name, fn)
    monkeypatch.setattr(agent_runs.run_tokens, "mint", lambda *_: "t" * 40)
    for mode in ("ask", "auto"):
        body = agent_runs.RunIn(agent_key="assistant", kind="chat", message="hi")
        asyncio.run(agent_runs.start_run(None, P, body, {"approval": mode, "skills": ["sql"]}))
    assert (
        sent[0]["rules"]
        == sent[1]["rules"]
        == {"actions": ["comment.create"], "tools_allow": ["context_read"]}
    )
    assert [s["input"]["approval"] for s in sent] == ["ask", "auto"]


def test_a_new_chat_carries_its_settings_into_the_run(ws, monkeypatch):
    made = NS(id=uuid.uuid4(), workspace_id=WS, user_id=ME, number=7, title="Plan the release", agent_key="x",
              model=None, effort=None, skills=[], approval="ask", scope={}, issue_id=None, task_id=None)  # fmt: skip

    async def new_chat(_db, _p, _ws, title, key):
        made.title, made.agent_key = title, key
        return made

    async def find(*_):
        return NS()

    async def oce(_m, _p):
        return [{"key": "sql"}]

    monkeypatch.setattr(agent_chats, "new_chat", new_chat)
    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agents, "oce", oce)
    db = Db()
    body = ChatIn(message="Plan the release", agent_key="planner", approval="auto", skills=["sql"])
    turn = asyncio.run(chat_turn.prepare(db, P, body))
    assert turn.new and turn.ref().number == 7 and made.agent_key == "planner"
    assert turn.extra == {"approval": "auto", "skills": ["sql"]}
    assert turn.run_in.conversation == f"{ME}:chat:{made.id}" and turn.run_in.agent_key == "planner"
    assert [m.role for m in db.added] == ["user"] and db.added[0].text == "Plan the release"


def test_the_old_sidebar_cannot_mix_conversation_id_with_chat_settings():
    old = ChatIn(message="hi", agent_key="helper", conversation_id="c1")
    turn = asyncio.run(chat_turn.prepare(None, P, old))
    assert turn.chat is None and turn.run_in.conversation == f"{ME}:c1" and turn.extra == {}
    assert turn.run_in.agent_key == "helper"
    with pytest.raises(HTTPException) as e:
        asyncio.run(chat_turn.prepare(None, P, old.model_copy(update={"model": "gpt-a"})))
    assert e.value.status_code == 422


# ---------- SSE frames ----------
def test_chat_frames_carry_the_chat_and_approvals_and_save_the_reply(monkeypatch):
    run_id, chat_id, finished = str(uuid.uuid4()), uuid.uuid4(), []

    class Turn:
        run_in, extra = NS(agent_key="planner"), {}

        def ref(self):
            return NS(model_dump=lambda **_: {"id": str(chat_id), "number": 3, "title": "Plan"})

        async def started(self, _db, rid):
            assert rid == run_id

        async def finish(self, ok, text):
            finished.append((ok, text))

    async def prepare(*_):
        return Turn()

    async def start_run(*_):
        return {"run_id": run_id}

    async def relay(_rid):
        yield b'event: delta\ndata: {"text": "Let me"}\n\n'
        yield (b'event: approval.needed\ndata: {"approval_id": "a1", "kind": "tool", "tool": "issues_comment", '
               b'"summary": "Post a comment"}\n\n')  # fmt: skip
        yield b": ping\n\n"
        yield b'event: run.finished\ndata: {"status": "succeeded", "output": "Done."}\n\n'

    monkeypatch.setattr(agentic.chat_turn, "prepare", prepare)
    monkeypatch.setattr(agentic, "start_run", start_run)
    monkeypatch.setattr(agentic, "relay", relay)
    resp = asyncio.run(agentic.chat(ChatIn(message="hi"), P, None))

    async def collect():
        return [c if isinstance(c, bytes) else c.encode() async for c in resp.body_iterator]

    frames = asyncio.run(collect())
    data = lambda f: json.loads(f.split(b"data: ")[1])  # noqa: E731
    assert frames[0].startswith(b"event: started")
    assert data(frames[0]) == {"agent": "planner", "run_id": run_id,
                               "chat": {"id": str(chat_id), "number": 3, "title": "Plan"}}  # fmt: skip
    assert frames[2].startswith(b"event: approval") and data(frames[2]) == {
        "run_id": run_id,
        "approval_id": "a1",
        "tool": "issues_comment",
        "summary": "Post a comment",
    }
    assert frames[3] == b": ping\n\n" and frames[4].startswith(b"event: done")
    assert finished == [(True, "Done.")]


def test_chat_tells_once_per_reason_that_the_agent_is_starting(monkeypatch):
    """R90: `agent.deploying` becomes the chat frame `deploying`, at most once per reason, with fixed fields."""
    run_id = str(uuid.uuid4())

    class Turn:
        run_in, extra = NS(agent_key="planner"), {}
        ref = lambda self: None  # noqa: E731

        async def started(self, _db, _rid):
            pass

        async def finish(self, ok, text):
            pass

    async def prepare(*_):
        return Turn()

    async def start_run(*_):
        return {"run_id": run_id}

    def dep(reason, **more):
        d = {
            "agent_key": "planner",
            "name": "Planner",
            "model": "gpt-6-luna",
            "effort": None,
            "reason": reason,
        }
        return b"event: agent.deploying\ndata: " + json.dumps(d | more).encode() + b"\n\n"

    async def relay(_rid):
        yield dep("waiting", agent_id="agt_secret_free_but_internal")
        yield dep("waiting")
        yield dep("starting")
        yield dep("starting")
        yield b'event: delta\ndata: {"text": "Hi"}\n\n'
        yield b'event: run.finished\ndata: {"status": "succeeded", "output": "Hi"}\n\n'

    monkeypatch.setattr(agentic.chat_turn, "prepare", prepare)
    monkeypatch.setattr(agentic, "start_run", start_run)
    monkeypatch.setattr(agentic, "relay", relay)
    resp = asyncio.run(agentic.chat(ChatIn(message="hi"), P, None))

    async def collect():
        return [c if isinstance(c, bytes) else c.encode() async for c in resp.body_iterator]

    frames = asyncio.run(collect())
    kinds = [f.split(b"\n")[0] for f in frames]
    assert kinds == [
        b"event: started",
        b"event: deploying",
        b"event: deploying",
        b"event: delta",
        b"event: done",
    ]
    sent = [json.loads(f.split(b"data: ")[1]) for f in frames[1:3]]
    base = {"agent_key": "planner", "name": "Planner", "model": "gpt-6-luna", "effort": None}
    assert sent == [base | {"reason": "waiting"}, base | {"reason": "starting"}]


def test_a_reply_cut_at_20k_is_saved_whole(monkeypatch):
    """CHAT-REPLY-CUT-AT-20K: oce-svc cuts `run.finished.output` at 20,000 characters; the saved reply is the
    run's full answer, as when the stream was closed. oce-svc not answering keeps the cut text."""
    run_id, full, finished, asked = str(uuid.uuid4()), "a" * 30_000, [], []

    class Turn:
        run_in, extra = NS(agent_key="planner"), {}
        ref = lambda self: None  # noqa: E731

        async def started(self, _db, _rid):
            pass

        async def finish(self, ok, text):
            finished.append((ok, len(text)))

    async def prepare(*_):
        return Turn()

    async def start_run(*_):
        return {"run_id": run_id}

    def chat_with(output, status="succeeded", error=None):
        async def relay(_rid):
            d = {"status": status, "output": output, "error": error}
            yield b"event: run.finished\ndata: " + json.dumps(d).encode() + b"\n\n"

        monkeypatch.setattr(agentic, "relay", relay)
        resp = asyncio.run(agentic.chat(ChatIn(message="hi"), P, None))

        async def collect():
            return [c async for c in resp.body_iterator]

        return [f.split(b"\n")[0] for f in asyncio.run(collect())]

    async def oce(method, params):
        asked.append((method, params))
        if down["on"]:
            raise HTTPException(503, "oce-svc unreachable")
        return {"status": "succeeded", "output": full}

    down = {"on": False}
    monkeypatch.setattr(agentic.chat_turn, "prepare", prepare)
    monkeypatch.setattr(agentic, "start_run", start_run)
    monkeypatch.setattr(agents, "oce", oce)
    assert chat_with(full[:20_000]) == [b"event: started", b"event: done"]
    assert finished == [(True, 30_000)] and asked == [("runs.get", {"run_id": run_id})]
    down["on"] = True
    assert chat_with(full[:20_000])[-1] == b"event: done" and finished[-1] == (True, 20_000)
    asked.clear()
    chat_with("short")  # not cut: nothing more is read
    chat_with("", "failed", "e" * 25_000)  # an error text is never read again
    assert asked == [] and finished[-2:] == [(True, 5), (False, 25_000)]


# ---------- propose tasks ----------
def test_propose_tasks_outlives_its_wait_and_names_a_run_that_is_not_done(ws, monkeypatch):
    """PROPOSE-WAIT-CUT-AT-120S: the client waits longer than `runs.wait`; a run that is still going is a 504
    with a plain text, not "oce-svc unreachable" and not "agent run running"."""
    calls, done = [], {"status": "succeeded", "result": {"tasks": [{"title": "Write the test"}]}}

    async def issue(*_):
        return NS(id=uuid.uuid4(), project_id=None), NS()

    async def nothing(*_, **__):
        return None

    async def pick(_db, _ws, _what, key=None):
        return key or "planner"

    async def ctx(*_):
        return {}

    async def start_run(*_):
        return {"run_id": "r1"}

    async def oce(method, params):
        calls.append((method, params))
        return done

    monkeypatch.setattr(agentic.access, "issue", issue)
    monkeypatch.setattr(agentic.authz, "check", nothing)
    monkeypatch.setattr(agentic.authz, "issue", lambda *_: None)
    monkeypatch.setattr(agentic.agent_pick, "pick", pick)
    monkeypatch.setattr(agentic, "_issue_ctx", ctx)
    monkeypatch.setattr(agentic, "start_run", start_run)
    monkeypatch.setattr(agents, "oce", oce)
    propose = lambda: asyncio.run(agentic.propose_tasks(uuid.uuid4(), None, P, None))  # noqa: E731
    out = propose()
    assert out.agent_key == "planner" and [t.title for t in out.tasks] == ["Write the test"]
    assert calls == [("runs.wait", {"run_id": "r1", "timeout_s": 180})]
    for status in ("queued", "running", "waiting", "paused"):
        done.update(status=status, result=None)
        with pytest.raises(HTTPException) as e:
            propose()
        assert e.value.status_code == 504, status
        assert e.value.detail == "the agent is still starting or working: try again in a minute"
    done.update(status="failed", error="all agent slots are busy")
    with pytest.raises(HTTPException) as e:
        propose()
    assert (e.value.status_code, e.value.detail) == (502, "agent run failed: all agent slots are busy")


def test_a_call_that_waits_gets_a_client_that_outlives_the_wait(monkeypatch):
    """PROPOSE-WAIT-CUT-AT-120S: `runs.wait` for 180 s through the 120 s client ended as "oce-svc unreachable"."""
    made = []

    class Client:
        def __init__(self, timeout=120):
            made.append(timeout)

        async def call(self, method, params):
            return method

    monkeypatch.setattr(agents.clients, "oce", Client)
    assert asyncio.run(agents.oce("runs.wait", {"run_id": "r1", "timeout_s": 180})) == "runs.wait"
    assert asyncio.run(agents.oce("runs.get", {"run_id": "r1"})) == "runs.get" and made == [200, 120]


# ---------- voice ----------
@pytest.fixture
def openai(ws, monkeypatch):
    calls, conf = [], {"api_key": KEY, "base_url": "https://api.openai.com/v1"}

    async def openai_conf(*_):
        return conf

    async def post(url, key, what, seconds, **kw):
        calls.append({"url": url, "key": key, **kw})
        if "client_secrets" in url:
            return {"value": "ek_123", "expires_at": 1_900_000_000, "session": {"model": "gpt-realtime-2.1"}}
        return {"text": " hello there "}

    async def find(*_):
        return NS(name="Planner", description="Plans releases")

    monkeypatch.setattr(agent_models, "openai_conf", openai_conf)
    monkeypatch.setattr(voice, "_post", post)
    monkeypatch.setattr(agents, "find", find)
    return NS(calls=calls, conf=conf)


class Upload:
    def __init__(self, data: bytes, name="note.webm", ctype="audio/webm") -> None:
        self.data, self.filename, self.content_type = data, name, ctype

    async def read(self, n: int = -1) -> bytes:
        return self.data[:n]


def test_voice_without_a_key_says_where_to_configure_it(openai):
    openai.conf["api_key"] = None
    for call in (lambda: voice.transcribe_voice(Upload(b"x"), [], P, None),
                 lambda: voice.create_voice_session(RealtimeIn(agent_key="planner"), NS(headers={}), P, None)):  # fmt: skip
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 400 and "configure OpenAI in Organization settings" in e.value.detail


def test_transcribe_sends_gpt_transcribe_with_language_hints(openai):
    out = asyncio.run(voice.transcribe_voice(Upload(b"OggS..."), ["en", "ja"], P, None))
    assert out.text == "hello there"
    sent = openai.calls[0]
    assert sent["url"].endswith("/audio/transcriptions") and sent["data"]["model"] == "gpt-transcribe"
    assert sent["data"]["languages[]"] == ["en", "ja"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(voice.transcribe_voice(Upload(b"x"), ["english"], P, None))
    assert e.value.status_code == 422
    with pytest.raises(HTTPException) as e:
        asyncio.run(voice.transcribe_voice(Upload(b"x" * (voice.MAX_AUDIO + 1)), [], P, None))
    assert e.value.status_code == 413


def test_realtime_key_is_ephemeral_uncached_and_hands_work_to_the_agent(openai):
    resp = NS(headers={})
    out = asyncio.run(voice.create_voice_session(RealtimeIn(agent_key="planner"), resp, P, None))
    assert out.model_dump() == {
        "client_secret": "ek_123",
        "expires_at": 1_900_000_000,
        "model": "gpt-realtime-2.1",
        "calls_url": "https://api.openai.com/v1/realtime/calls",
    }
    assert resp.headers["Cache-Control"] == "no-store" and KEY not in out.model_dump_json()
    session = openai.calls[0]["json"]["session"]
    assert session["model"] == "gpt-realtime-2.1" and session["type"] == "realtime"
    assert [t["name"] for t in session["tools"]] == ["ask_agent"]
    assert session["tools"][0]["parameters"]["required"] == ["request"]
    assert "ask_agent" in session["instructions"] and "Planner" in session["instructions"]


def test_realtime_call_goes_to_the_base_that_minted_the_key(openai):
    openai.conf["base_url"] = "https://llm.example.com/openai/v1"
    out = asyncio.run(voice.create_voice_session(RealtimeIn(agent_key="planner"), NS(headers={}), P, None))
    assert openai.calls[0]["url"] == "https://llm.example.com/openai/v1/realtime/client_secrets"
    assert out.calls_url == "https://llm.example.com/openai/v1/realtime/calls"


def test_openai_errors_never_echo_the_key():
    r = NS(status_code=400, json=lambda: {"error": {"message": f"bad file for key {KEY} (sk-proj-abc*** )"}})
    e = voice._fail(r, KEY, "transcription")
    assert e.status_code == 422 and KEY not in e.detail and "sk-proj" not in e.detail
    r401 = NS(status_code=401, json=lambda: {"error": {"message": f"Incorrect API key provided: {KEY[:8]}…"}})
    assert "sk-" not in voice._fail(r401, KEY, "transcription").detail


# ---------- NON_AGENTIC ----------
ROUTERS = (agent_chats.router, agent_models.router, agent_skills.router, voice.router, agentic.router)


@pytest.fixture
def client():
    app = FastAPI()
    for r in ROUTERS:
        app.include_router(r)
    app.dependency_overrides[current] = lambda: P
    app.dependency_overrides[get_db] = lambda: None
    return TestClient(app)


def test_non_agentic_true_refuses_every_new_route(client, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    cid = uuid.uuid4()
    for method, path in (("get", "/api/v1/agentic/agent-chats"), ("get", f"/api/v1/agentic/agent-chats/{cid}"),
                         ("get", "/api/v1/agentic/agent-chats/by-number/1"),
                         ("patch", f"/api/v1/agentic/agent-chats/{cid}"), ("put", "/api/v1/agentic/agent-chats/pins"),
                         ("delete", f"/api/v1/agentic/agent-chats/{cid}"), ("post", "/api/v1/agentic/chat-attachments"),
                         ("get", "/api/v1/agentic/models"), ("get", "/api/v1/agentic/skills"),
                         ("put", "/api/v1/agentic/skills"), ("delete", "/api/v1/agentic/skills/sql"),
                         ("post", "/api/v1/agentic/voice/transcribe"), ("post", "/api/v1/agentic/voice/realtime"),
                         ("post", "/api/v1/agentic/chat")):  # fmt: skip
        assert client.request(method, path).status_code == 403, path


def test_non_agentic_false_reaches_the_route(client, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")

    async def in_ws(*_):
        raise HTTPException(404, "the route's own check ran")

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    r = client.get("/api/v1/agentic/models")
    assert r.status_code == 404 and r.json()["detail"] == "the route's own check ran"
