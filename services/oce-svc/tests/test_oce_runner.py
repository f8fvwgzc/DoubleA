"""Chat, propose and plan runs on the agent's own OpenClaw Enterprise Agent (runners/oce.py, R88, R90).

OCC is tests/fake_occ.py over the real client. Redis, the run history and work-svc are in-memory fakes
(tests/fake_run.py): no network, no Postgres, no real OCC. Live control is in test_oce_control.py, execute.py in
test_execute.py.
"""

import asyncio
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS

import pytest
from app import seeds
from app.features import execute, registry, tools, web_tools
from app.runners import approval, oce
from app.runners.base import Stopped
from app.utils import models, occ, occ_agents, occ_locks
from sqlalchemy.dialects import postgresql

from . import fake_occ_chat as fc
from .fake_occ import FakeOcc
from .fake_run import AGENT, ASK, LATER, MODEL_KEY, SYSTEM, TURNS, WS, Stub, install, make_ctx, stub, until
from .fake_store import FakeRedis

EARLIER_TURNS = oce.earlier_turns  # the real one: the `env` fixture replaces it


@pytest.fixture(autouse=True)
def env(monkeypatch):
    """fake_run's state on a Redis that also has what the first-request lock needs (utils/occ_locks.py)."""
    state = install(monkeypatch)
    state.redis = FakeRedis()
    monkeypatch.setattr(occ_locks, "redis", lambda: state.redis)
    yield state
    occ.use_transport(None)


@pytest.fixture
def fake():
    f = FakeOcc().install()
    f.agents[AGENT] = {"id": AGENT, "activeRevisionId": "rev_1", "desiredRuntimeState": "running"}
    return f


@pytest.fixture
def work(monkeypatch):
    calls = []

    async def as_agent(method, _token, **kw):
        calls.append((method, kw))
        return {"ok": True}

    monkeypatch.setattr(tools.clients, "as_agent", as_agent)
    return calls


@pytest.fixture
def asked(monkeypatch):
    state = {"answers": [], "asked": []}

    async def ask(_ctx, kind, request, _text):
        state["asked"].append((kind, request["tool"]))
        return state["answers"].pop(0)

    monkeypatch.setattr(approval, "ask", ask)
    return state


@pytest.fixture
def synced(monkeypatch):
    """occ_agents.schedule (the runner imports it lazily): records (ws_key, wait_for)."""
    calls = []
    monkeypatch.setitem(vars(oce), "occ_agents", NS(away=occ_agents.away, schedule=lambda ws, wait_for=(): calls.append((ws, list(wait_for)))))  # fmt: skip
    return calls


def run(ctx) -> None:
    asyncio.run(oce.execute(ctx))


def bodies(fake: FakeOcc) -> list[dict]:
    return [r["json"] for r in fake.calls("POST", r"/agents/[^/]+/chat")]


def test_first_request_streams_deltas_into_the_run(fake):
    ctx = make_ctx()
    fake.chat_scripts[AGENT] = [fc.reply("Hel", "lo")]
    run(ctx)
    (req,) = fake.calls("POST", f"/agents/{AGENT}/chat")
    body, label = req["json"], "dw1-" + hashlib.sha256(ctx.session_key.encode()).hexdigest()[:60]
    assert body["user"] == label and len(label.encode()) <= 128 and body["stream"] is True
    assert body["messages"] == [SYSTEM, ASK] and body["tool_choice"] == "auto" and "model" not in body
    names = [t["function"]["name"] for t in body["tools"]]
    assert "doublea_web_search" in names and "web_search" not in names and "issues_comment" in names
    assert all(t["type"] == "function" and set(t["function"]) == {"name", "description", "parameters"}
               for t in body["tools"])  # fmt: skip
    assert req["query"] == "" and not [h for h in req["headers"] if h.startswith("x-openclaw-")]
    assert ctx.output == ["Hel", "lo"] and ctx.emit.of("delta") == [{"text": "Hel"}, {"text": "lo"}]
    assert ctx.emit.of("message") == [{"text": "Hello"}], "the full text is stored once"


def test_a_run_without_tools_sends_none(fake):
    ctx = make_ctx(rules={})
    fake.chat_scripts[AGENT] = [fc.reply("ok")]
    run(ctx)
    assert "tools" not in bodies(fake)[0] and "tool_choice" not in bodies(fake)[0]


def test_tool_calls_run_then_the_answer_continues(fake, work, asked):
    ctx = make_ctx(mode="ask")
    args = {"issue_id": "i1", "body": "x" * 700}
    sent = json.dumps(args)
    assert len(sent) > 2 * fc.SLICE, "arrives in three slices"
    fake.chat_scripts[AGENT] = [fc.tool_turn(("issues_comment", args, "call_1")), fc.reply("Posted.")]
    asked["answers"] = ["accept"]
    run(ctx)
    assert [k for k, _ in ctx.emit if k.startswith("tool.")] == ["tool.call", "tool.result"]
    assert ctx.emit.of("tool.call") == [{"call_id": "call_1", "name": "issues_comment", "arguments": sent}]
    assert ctx.emit.of("tool.result")[0]["ok"] is True and asked["asked"] == [("tool", "issues_comment")]
    assert work == [("issues.add_agent_comment", args)]
    first, second = bodies(fake)
    call = {"id": "call_1", "type": "function", "function": {"name": "issues_comment", "arguments": sent}}
    result = {"role": "tool", "tool_call_id": "call_1", "content": json.dumps({"ok": True})}
    assert second["messages"] == [SYSTEM, {"role": "assistant", "content": "", "tool_calls": [call]}, result]
    assert (
        second["user"] == first["user"]
        and second["tools"] == first["tools"]
        and second["tool_choice"] == "auto"
    )
    assert ctx.text == "Posted."


def test_two_calls_in_one_answer_run_in_order(fake, work):
    ctx = make_ctx()
    calls = (("issues_get", {"issue_id": "a"}, "c1"), ("issues_get", {"issue_id": "b"}, "c2"))
    fake.chat_scripts[AGENT] = [fc.tool_turn(*calls, preamble="Let me look."), fc.reply("Both open.")]
    run(ctx)
    msgs = bodies(fake)[1]["messages"]
    assert msgs[1]["content"] == "Let me look." and [c["id"] for c in msgs[1]["tool_calls"]] == ["c1", "c2"]
    assert [m["tool_call_id"] for m in msgs[2:]] == ["c1", "c2"] and [kw for _, kw in work] == [
        {"issue_id": "a"}, {"issue_id": "b"}]  # fmt: skip
    assert ctx.emit.of("message") == [{"text": "Let me look."}, {"text": "Both open."}]


def test_web_search_goes_out_under_its_wire_name_and_comes_back(fake, monkeypatch):
    async def search(_ws, query, _domains=None):
        return {"answer": f"found {query}"}

    monkeypatch.setattr(web_tools, "search", search)
    ctx = make_ctx()
    fake.chat_scripts[AGENT] = [fc.tool_turn(("doublea_web_search", {"query": "py"}, "w1")), fc.reply("ok")]
    run(ctx)
    assert ctx.emit.of("tool.call")[0]["name"] == "web_search"
    msgs = bodies(fake)[1]["messages"]
    assert msgs[1]["tool_calls"][0]["function"]["name"] == "doublea_web_search"
    assert json.loads(msgs[2]["content"]) == {"answer": "found py"}
    allowed = tools.available({"tools_allow": ["web_search"]})
    assert execute.prompt_tool_names("oce", allowed) == ["doublea_web_search"]
    assert execute.prompt_tool_names("codex", allowed) == ["web_search"]


def test_an_error_event_fails_the_run_with_what_to_do(fake):
    quota = "You exceeded your current quota, please check your plan and billing details."  # OpenAI's text
    fake.chat_scripts[AGENT] = [[*fc.text("Hi"), fc.error(quota, "insufficient_quota")]]
    with pytest.raises(RuntimeError, match="no credits left"):
        run(make_ctx())


def test_a_stream_without_done_is_cut_off(fake):
    fake.chat_scripts[AGENT] = [fc.sse(fc.text("Hel"), done=False)]
    with pytest.raises(RuntimeError, match="cut off"):
        run(make_ctx())


def test_a_stopped_agent_and_no_occ(fake):
    fake.agents[AGENT]["desiredRuntimeState"] = "stopped"
    with pytest.raises(models.ModelUnavailable) as e:  # nothing was asked yet: a task then waits (NOT_NOW)
        run(make_ctx())
    assert str(e.value) == occ_agents.STARTING and str(e.value) in occ_agents.NOT_NOW
    fake.down = True
    with pytest.raises(oce.NotConnected, match="not reachable"):
        run(make_ctx())


def test_a_stopped_or_missing_agent_asks_for_a_sync_of_its_workspace(fake, synced):
    """NO-RESYNC-ON-404-503: without it every run fails until the next reconcile (up to 10 minutes)."""
    fake.agents[AGENT]["desiredRuntimeState"] = "stopped"
    with pytest.raises(models.ModelUnavailable, match=occ_agents.STARTING):
        run(make_ctx())
    gone = "agt_923e4567-e89b-42d3-a456-426614174000"
    with pytest.raises(models.ModelUnavailable, match=occ_agents.REMOVED):
        run(make_ctx(agent_id=gone))
    assert synced == [(WS, [AGENT]), (WS, [gone])]
    fake.agents[AGENT]["desiredRuntimeState"] = "running"
    fake.chat_scripts[AGENT] = [[fc.error("boom")]]
    with pytest.raises(RuntimeError, match="the agent failed"):
        run(make_ctx())
    assert len(synced) == 2, "an agent error is not a missing Agent"


def test_an_error_never_holds_the_workspaces_model_key(fake):
    """SEC-2: the key is not `sk-` shaped, so only the exact value can mask it."""
    fake.chat_scripts[AGENT] = [
        [fc.error(f"upstream refused {MODEL_KEY}")],
        (500, {"error": {"message": MODEL_KEY}}),
    ]
    for _ in range(2):
        with pytest.raises(RuntimeError) as e:
            run(make_ctx())
        assert MODEL_KEY not in str(e.value) and "[redacted]" in str(e.value)


# ---------- the session label and the history bootstrap ----------
def test_the_label_changes_with_the_revision_and_the_person():
    key = f"ws:{WS}:agent:planner:by:u1:conv-1"
    assert (
        oce.label(key) == "dw1-" + hashlib.sha256(key.encode()).hexdigest()[:60]
    ), "no revision: the key alone"
    labels = {oce.label(key), oce.label(key, "rev_1"), oce.label(key, "rev_2"),
              oce.label(key.replace("by:u1", "by:u2"), "rev_1")}  # fmt: skip
    assert len(labels) == 4 and all(len(x.encode()) <= 128 for x in labels)


def test_history_goes_once_to_each_session(fake, env):
    env.turns = TURNS
    fake.chat_scripts[AGENT] = [fc.reply("ok") for _ in range(4)]
    run(make_ctx(conversation="conv-1", revision="rev_1"))
    run(make_ctx(conversation="conv-1", revision="rev_1"))  # OCC keeps this session: nothing is sent again
    run(make_ctx(conversation="conv-1", revision="rev_2"))  # a redeploy: a new revision is a new session
    run(make_ctx(revision="rev_2"))  # outside a conversation: nothing to send
    b = bodies(fake)
    assert b[0]["messages"] == [SYSTEM, *TURNS, ASK] and b[1]["messages"] == [SYSTEM, ASK]
    assert b[2]["messages"] == [SYSTEM, *TURNS, ASK] and b[3]["messages"] == [SYSTEM, ASK]
    assert b[0]["user"] == b[1]["user"] != b[2]["user"]
    assert [(c, by, after is None) for c, by, after in env.asked] == [
        ("conv-1", "u1", True), ("conv-1", "u1", False), ("conv-1", "u1", True)]  # fmt: skip


def test_a_session_that_comes_back_gets_only_what_it_missed(fake, env):
    """HISTORY-GAP-ON-SWITCH-BACK: the mark is when the last run that the session holds was made."""
    env.turns, env.later = TURNS, LATER
    t0 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    fake.chat_scripts[AGENT] = [fc.reply("ok") for _ in range(3)]
    run(make_ctx(conversation="c", revision="rev_1", created_at=t0))
    run(make_ctx(conversation="c", revision="rev_2", created_at=t0 + timedelta(minutes=5)))
    run(make_ctx(conversation="c", revision="rev_1", created_at=t0 + timedelta(minutes=9)))
    assert bodies(fake)[2]["messages"] == [SYSTEM, *LATER, ASK], "the turn that ran on the other revision"
    assert env.asked[2] == ("c", "u1", t0), "only runs made after this session's last one"
    marks = sorted(env.redis.data.values())
    assert marks == [(t0 + timedelta(minutes=5)).isoformat(), (t0 + timedelta(minutes=9)).isoformat()]


def test_a_first_request_that_fails_sends_the_history_again(fake, env):
    env.turns = TURNS
    fake.agents[AGENT]["desiredRuntimeState"] = "stopped"
    with pytest.raises(models.ModelUnavailable):
        run(make_ctx(conversation="c"))
    assert env.redis.data == {}, "OCC never answered: the session has no mark"
    fake.agents[AGENT]["desiredRuntimeState"] = "running"
    fake.chat_scripts[AGENT] = [fc.reply("ok")]
    run(make_ctx(conversation="c"))
    assert bodies(fake)[-1]["messages"] == [SYSTEM, *TURNS, ASK]


async def sent(s: Stub) -> None:
    """Wait until the stub client got a request."""
    for _ in range(10_000):
        if s.bodies:
            return
        await asyncio.sleep(0)
    raise AssertionError("no request was sent")


def stop_at(env, monkeypatch, *first: object) -> list[dict]:
    """A run whose first answer is `first` and then hangs is stopped there; then one more run of the same
    conversation → the two request bodies."""
    env.turns = TURNS
    s = stub(monkeypatch, [*first, asyncio.Event()], fc.reply("ok"))

    async def go():
        ctx = make_ctx(conversation="c", revision="rev_9")
        task = asyncio.create_task(oce.execute(ctx))
        await sent(s)
        if first:
            await until(ctx, "delta", len(first))
        ctx.control.dispatch({"type": "stop"})
        with pytest.raises(Stopped):
            await task
        env.marks = dict(env.redis.data)
        await oce.execute(make_ctx(conversation="c", revision="rev_9"))

    asyncio.run(go())
    return s.bodies


def test_a_stop_before_occ_sent_anything_leaves_no_mark(env, monkeypatch):
    """HISTORY-MARK-NOT-TIED-TO-AN-ANSWER (a): before, the mark was written and the next message went out
    without the conversation, though the cancelled request may never have reached the agent."""
    first, second = stop_at(env, monkeypatch)
    assert env.marks == {}, "no mark, and the first-request lock is free again"
    assert first["messages"] == second["messages"] == [SYSTEM, *TURNS, ASK]


def test_a_stop_in_the_middle_of_the_answer_moves_the_mark(env, monkeypatch):
    _, second = stop_at(env, monkeypatch, *fc.text("Hel"))
    assert len(env.marks) == 1 and second["messages"] == [SYSTEM, ASK]


def test_an_answer_that_was_cut_moves_the_mark_like_a_stop(fake, env):
    """HISTORY-MARK-NOT-TIED-TO-AN-ANSWER (b): before, a cut or an error after part of the answer left no mark,
    so the next run sent the same 20 turns again into the same session."""
    env.turns = TURNS
    fake.chat_scripts[AGENT] = [[fc.error("boom")], fc.sse(fc.text("Hel"), done=False), [fc.error("boom")],
                                fc.reply("ok")]  # fmt: skip
    with pytest.raises(RuntimeError, match="the agent failed"):
        run(make_ctx(conversation="c"))
    assert env.redis.data == {}, "an error before any event: OCC's session may hold nothing"
    with pytest.raises(RuntimeError, match="cut off"):
        run(make_ctx(conversation="c"))
    marks = dict(env.redis.data)
    assert len(marks) == 1, "part of the answer came: the session holds what was sent"
    with pytest.raises(RuntimeError, match="the agent failed"):
        run(make_ctx(conversation="c"))
    run(make_ctx(conversation="c"))
    b = bodies(fake)
    assert b[0]["messages"] == b[1]["messages"] == [SYSTEM, *TURNS, ASK]
    assert b[2]["messages"] == b[3]["messages"] == [SYSTEM, ASK] and list(env.redis.data) == list(marks)


def two_runs(env, monkeypatch, *third: object) -> tuple[list[dict], datetime]:
    """Two runs of one conversation that overlap: the older one (made at t0) is asked first, the newer one
    (t0 + 5 s) while the older still waits for its answer. → the request bodies, t0."""
    env.turns = TURNS
    gates = [asyncio.Event(), asyncio.Event()]
    s = stub(monkeypatch, [gates[0], *fc.reply("one")], [gates[1], *fc.reply("two")], *third)
    t0 = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)

    async def go():
        def start(seconds: int) -> asyncio.Task:
            ctx = make_ctx(conversation="c", revision="rev_9", created_at=t0 + timedelta(seconds=seconds))
            return asyncio.create_task(oce.execute(ctx))

        older = start(0)
        await sent(s)
        newer = start(5)
        await asyncio.sleep(0.05)
        env.at_once = len(s.bodies)  # requests open at the same time
        gates[1].set()  # the newer run's answer would end first
        await asyncio.sleep(0.05)
        gates[0].set()
        await asyncio.gather(older, newer)
        if third:
            await start(30)

    asyncio.run(go())
    return s.bodies, t0


def test_two_runs_at_once_send_the_history_once(env, monkeypatch):
    """HISTORY-TWO-RUNS-AT-ONCE: before, both read "no mark" and both sent the last 20 turns under one label."""
    (first, second), t0 = two_runs(env, monkeypatch)
    assert env.at_once == 1, "the newer run waits until the first request of the older one has ended"
    assert first["messages"] == [SYSTEM, *TURNS, ASK] and second["messages"] == [SYSTEM, ASK]
    assert [after for _, _, after in env.asked] == [None, t0], "the newer run read the older one's mark"
    mark = (t0 + timedelta(seconds=5)).isoformat()
    assert list(env.redis.data.values()) == [mark], "the mark of the newer run, and no lock is left"


def test_the_mark_never_moves_back(env, monkeypatch):
    """The wait for the other run's first request is bounded. After it both go on, as before the lock; the run
    that answers last is the older one, and it must not put the mark back to its own time."""
    monkeypatch.setattr(oce, "FIRST_WAIT_S", 0.0)
    (first, second, _), t0 = two_runs(env, monkeypatch, fc.reply("three"))
    assert env.at_once == 2 and first["messages"] == second["messages"] == [SYSTEM, *TURNS, ASK]
    assert env.asked[2][2] == t0 + timedelta(seconds=5), "before: t0, so the newer run's turn was sent again"


def test_replay_mode_sends_no_label_and_the_whole_transcript(fake, env, work, monkeypatch):
    monkeypatch.setattr(oce.settings(), "oce_chat_history", "replay")
    env.turns = TURNS
    fake.chat_scripts[AGENT] = [fc.tool_turn(("issues_get", {"issue_id": "i1"}, "c1"), preamble="Looking."),
                                fc.reply("Done.")]  # fmt: skip
    run(make_ctx(conversation="conv-1"))
    first, second = bodies(fake)
    assert "user" not in first and "user" not in second and env.redis.data == {}
    assert first["messages"] == [SYSTEM, *TURNS, ASK]
    assert second["messages"][:4] == [SYSTEM, *TURNS, ASK] and second["messages"][4]["content"] == "Looking."
    assert second["messages"][5]["role"] == "tool" and len(second["messages"]) == 6


def test_history_is_only_the_same_persons_runs(monkeypatch):
    """SEC-1, HISTORY-TRUSTS-CONVERSATION: a conversation string that another member sends finds nothing."""
    seen = []

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, q):
            seen.append(str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})))
            return NS(all=lambda: [])

    monkeypatch.setattr(oce, "Session", Db)
    after = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    asyncio.run(EARLIER_TURNS(WS, "alice:chat:1", uuid.uuid4(), "bob", after))
    asyncio.run(EARLIER_TURNS(WS, "alice:chat:1", uuid.uuid4()))
    mine, nobody = seen
    assert (
        "trigger ->> 'by') AS VARCHAR) = 'bob'" in mine and "created_at > '2026-12-17 09:00:00+00:00'" in mine
    )
    assert "trigger ->> 'by') AS VARCHAR) IS NULL" in nobody, "no person: no person's runs"
    assert "created_at >" not in nobody and "'succeeded'" in mine and "LIMIT 20" in mine


# ---------- the tool call limit ends the turn ----------
def test_past_the_tool_limit_one_more_answer_then_the_run_ends(fake, work):
    """TOOL-LIMIT-NOT-A-STOP: before, the model was asked again for every round until the harness timeout."""
    look = ("issues_get", {"issue_id": "a"})
    fake.chat_scripts[AGENT] = [fc.tool_turn(look, look, look), fc.tool_turn(look), fc.reply("never sent")]
    ctx = make_ctx(max_calls=2)
    with pytest.raises(RuntimeError, match=r"tool call limit reached \(2\)"):
        run(ctx)
    assert len(bodies(fake)) == 2 and len(work) == 2, "two model requests, two real calls"
    assert [r["ok"] for r in ctx.emit.of("tool.result")] == [True, True, False]


def test_a_model_that_stops_at_the_limit_finishes(fake, work):
    look = ("issues_get", {"issue_id": "a"})
    fake.chat_scripts[AGENT] = [fc.tool_turn(look, look), fc.reply("Done with what I have.")]
    ctx = make_ctx(max_calls=1)
    run(ctx)
    assert ctx.text == "Done with what I have." and len(work) == 1


def test_calls_that_never_reach_a_tool_count_too(fake, work):
    """Unknown tools were not counted at all, so they never reached the limit."""
    nope = ("no_such_tool", {})
    fake.chat_scripts[AGENT] = [fc.tool_turn(nope, nope), fc.tool_turn(nope), fc.reply("never sent")]
    with pytest.raises(RuntimeError, match="tool call limit reached"):
        run(make_ctx(max_calls=1))
    assert len(bodies(fake)) == 2 and work == []


def test_declined_calls_count_and_the_model_is_told_about_the_limit(fake, work, asked):
    """TOOL-LIMIT-ENDS-WITHOUT-WARNING: before, declined calls used up a counter of the runner only, so the run
    failed with "tool call limit reached" though no call had ever been answered with the limit error."""
    post = ("issues_comment", {"issue_id": "i", "body": "x"})
    fake.chat_scripts[AGENT] = [fc.tool_turn(post), fc.tool_turn(post), fc.tool_turn(post),
                                fc.reply("Done with what I have.")]  # fmt: skip
    asked["answers"] = ["decline", "decline"]
    ctx = make_ctx(mode="ask", max_calls=2)
    run(ctx)
    results = [r["result"] for r in ctx.emit.of("tool.result")]
    assert [r.get("decision") for r in results[:2]] == ["decline", "decline"] and tools.is_limit(results[2])
    assert len(asked["asked"]) == 2, "nobody is asked about a call that is over the limit"
    assert work == [] and ctx.tool_ctx.calls == 3 and ctx.text == "Done with what I have."
    fake.chat_scripts[AGENT] = [fc.tool_turn(post) for _ in range(4)]
    asked["answers"] = ["decline", "decline"]
    with pytest.raises(RuntimeError, match=r"tool call limit reached \(2\)"):  # told once, it asked again
        run(make_ctx(mode="ask", max_calls=2))


def test_runner_keys_match_everywhere():
    assert set(execute.RUNNERS) == {"oce", "codex"} == {h["runner"] for h in seeds.HARNESS}
    for key in execute.RUNNERS:
        registry.HarnessIn.model_validate({"key": "probe", "runner": key, "output": "text"})
    with pytest.raises(ValueError):
        registry.HarnessIn.model_validate({"key": "probe", "runner": "openclaw", "output": "text"})
