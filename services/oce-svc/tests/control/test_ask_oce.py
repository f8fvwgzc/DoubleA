"""Ask an agent through OpenClaw Enterprise: the real service against FakeOcc over HTTP."""

import json
import threading

import httpx
import pytest
from app.utils import occ

from ..fake_occ import FakeOcc
from ..fake_occ_chat import reply, tool_turn
from .conftest import OPENAI_KEY, task
from .test_approvals import answer
from .test_ask import frames
from .test_authz import INVOICE, asked, customers, policy  # noqa: F401  (policy: the fixture)
from .test_services import Site

go = threading.Event()  # what HOLD waits for


class Talk(dict):
    """Every agent's next answer. `CALL: <tool> {json}` calls a tool; HOLD waits; BROKE fails."""

    def get(self, *_):
        return [self.turn]

    def turn(self, body: dict):
        last = body["messages"][-1]
        text = last["content"]
        if last["role"] == "tool":
            return reply("It gave ", text)
        for line in text.splitlines():
            if line.startswith("CALL: "):
                name, args = line[6:].split(" ", 1)
                return tool_turn((name, args))
        if "HOLD" in text:
            go.wait(30)
        if "BROKE" in text:
            return 500, {"error": {"message": f"401 unauthorized: Incorrect API key provided: {OPENAI_KEY}"}}
        return reply("You said: ", text)


@pytest.fixture(scope="module")
def oce(service):
    fake = FakeOcc()
    fake.deploy_steps, fake.chat_scripts = [], Talk()

    def over_http(req: dict):
        if fake.down:
            raise ConnectionResetError
        r = fake.handle(
            httpx.Request(
                req["method"], fake.url + req["target"], headers=req["headers"], content=req["body"]
            )
        )
        return r.status_code, {"content-type": r.headers.get("content-type", "application/json")}, r.content

    with Site(over_http) as site:
        service.stop()
        service.start(OCC_URL=site.url, OCC_API_KEY=occ.TEST_KEY, OCE_MAX_RUNNING_AGENTS="20")
        try:
            yield fake
        finally:
            go.set()
            service.stop()
            service.start()


@pytest.fixture(scope="module")
def ns(service, oce):
    ns = service.space()
    service.billing(ns)
    service.agent(ns, tools=["billing.*"], effort="low")
    return ns


def ask(service, ns: str, message: str, want: int = 200, wait_s: int = 30, key=None, **more) -> dict:
    return service.call(
        "POST",
        f"/namespaces/{ns}/agents/coder/ask",
        {"message": message, "wait_s": wait_s, **more},
        want,
        key,
    )


def chats(oce) -> list[dict]:
    return [r["json"] for r in oce.calls("POST", "/agents/[^/]+/chat")]


def test_an_agent_answers(service, oce, ns):
    before = service.call("GET", f"/namespaces/{ns}/agents/coder")["oce"]
    assert before["synced"] and before["agent_id"] in oce.agents
    r = ask(service, ns, "Hello")
    assert (r["status"], r["output"], r["error"]) == ("succeeded", "You said: Hello", None)
    assert (r["model"], r["effort"], r["kind"]) == ("gpt-5.6-terra", "low", "ask")
    assert service.call("GET", f"/namespaces/{ns}/agents/coder")["oce"]["state"] == "running"
    sent = chats(oce)[-1]
    assert sent["messages"][0]["role"] == "system" and "You work." in sent["messages"][0]["content"]
    assert [t["function"]["name"] for t in sent["tools"]] == [INVOICE]
    assert OPENAI_KEY in oce.secrets.values() and OPENAI_KEY not in json.dumps(chats(oce))
    assert service.call("GET", "/status")["parts"]["openclaw_enterprise"] == "ok"


def test_a_conversation_belongs_to_one_client_and_person(service, oce, ns):
    key = service.call("POST", "/clients", {"name": f"chat-{ns}", "scopes": ["run"]}, 201)["key"]
    first = len(chats(oce))
    who = [{"user": "ann"}, {"user": "ann"}, {"user": "bob"}, {}, {"user": "ann", "key": key}]
    for more in who:
        assert ask(service, ns, "Go on", conversation="c-1", **more)["status"] == "succeeded"
    ask(service, ns, "Go on", user="ann", conversation="c-2")
    sessions = [c["user"] for c in chats(oce)[first:]]
    assert sessions[0] == sessions[1] and len(set(sessions)) == 5


def test_a_tool_call_is_checked_run_and_shown(service, oce, ns):
    r = ask(service, ns, f'CALL: {INVOICE} {{"customer": "ask-{ns}", "amount": 5}}', user="ann")
    assert r["status"] == "succeeded" and "svc-secret" not in json.dumps(r) and "[redacted]" in r["output"]
    h = service.seen("billing")[-1]["headers"]
    assert (h["x-api-key"], h["x-oce-run"], h["x-oce-user"]) == ("svc-secret-1234567890", r["id"], "ann")
    got = frames(service.call("GET", f"/namespaces/{ns}/runs/{r['id']}/events"))
    names = [e[1] for e in got]
    assert names.index("tool.call") < names.index("tool.result") < names.index("run.finished")
    assert "svc-secret" not in json.dumps(got)
    for call, text in (
        (f'{INVOICE} {{"amount": 5}}', "missing argument 'customer'"),
        ("exec {}", "not available to you"),
    ):
        assert text in ask(service, ns, f"CALL: {call}")["output"]


def test_a_person_approves_a_tool_call_of_an_ask(service, oce, policy):  # noqa: F811
    ns = service.space(authz={"url": policy.url})
    service.billing(ns)
    service.agent(ns, tools=["billing.*"])
    r = ask(service, ns, f'CALL: {INVOICE} {{"customer": "a-person-{ns}"}}', 403)
    assert r["error"]["code"] == "approval_required"  # the question itself is asked about too
    service.call("PUT", f"/namespaces/{ns}/authz", {"url": policy.url, "actions": ["tool.call"]})
    for decision, text in (("decline", "a person did not approve"), ("accept", f"invoices/a-person-{ns}")):
        r = ask(service, ns, f'CALL: {INVOICE} {{"customer": "a-person-{ns}"}}', 202, conversation="c-1")
        assert r["status"] == "waiting" and r["approvals"][0]["request"]["reason"] == "large amount"
        assert (f"a-person-{ns}" in customers(service)) is False
        answer(service, ns, r, decision)
        path = f"/namespaces/{ns}/runs/{r['id']}"  # the decision reaches the run a moment after the call
        done = service.until(lambda p=path: service.call("GET", p), lambda x: x["finished_at"])
        assert done["status"] == "succeeded" and text in done["output"]
    q = asked(policy, ns)[-1]
    assert q["context"]["conversation"] == "c-1" and q["context"]["kind"] == "chat"


def test_a_pause_closes_the_open_approval_of_an_ask(service, oce, policy):  # noqa: F811
    """The tool does not run and the model hears of no refusal; after `resume` the same call is asked about again."""
    ns = service.space(authz={"url": policy.url, "actions": ["tool.call"]})
    service.billing(ns)
    service.agent(ns, tools=["billing.*"])
    who = f"a-person-{ns}"
    r = ask(service, ns, f'CALL: {INVOICE} {{"customer": "{who}"}}', 202)
    path, before = f"/namespaces/{ns}/runs/{r['id']}", len(chats(oce))

    def now(ok) -> dict:
        return service.until(lambda: service.call("GET", path), ok, 10)

    service.call("POST", f"{path}/control", {"action": "pause"})
    assert now(lambda x: x["status"] == "paused")["approvals"] == []
    assert answer(service, ns, r, "accept", 409)["error"]["code"] == "conflict"
    assert who not in customers(service) and len(chats(oce)) == before
    service.call("POST", f"{path}/control", {"action": "resume"})
    again = now(lambda x: x["status"] == "waiting")
    assert again["approvals"][0]["id"] != r["approvals"][0]["id"]
    assert len(asked(policy, ns)) == 2 and who not in customers(service)
    answer(service, ns, again, "accept")
    done = now(lambda x: x["finished_at"])
    assert done["status"] == "succeeded" and f"invoices/{who}" in done["output"] and who in customers(service)
    names = [e[1] for e in frames(service.call("GET", f"{path}/events"))]
    assert names.index("approval.resolved") < names.index("run.paused") < names.index("run.resumed")
    assert names.count("tool.call") == names.count("tool.result") == 1


def test_a_run_is_paused_told_more_and_stopped(service, oce, ns):
    go.clear()
    r = ask(service, ns, "HOLD", 202, wait_s=0)
    run = f"/namespaces/{ns}/runs/{r['id']}"

    def is_(status: str) -> None:
        service.until(lambda: service.call("GET", run)["status"], lambda s: s == status)

    service.until(lambda: chats(oce)[-1]["messages"][-1]["content"], lambda t: t == "HOLD")
    with httpx.stream(
        "GET", f"{service.base}/v1{run}/events", headers=service.http.headers, timeout=60
    ) as live:
        service.call("POST", f"{run}/control", {"action": "pause", "user": "ann"})
        is_("paused")
        assert service.call("GET", run, params={"wait_s": 30})["status"] == "paused"
        service.call("POST", f"{run}/message", {"text": "Use euros"})
        service.call("POST", f"{run}/control", {"action": "resume"})
        assert service.call("GET", run, params={"wait_s": 30})["output"].endswith("You said: Use euros")
        got = frames(live.read().decode())
    assert [e[1] for e in got if e[1].startswith(("run.", "user."))] == [
        "run.queued", "run.started", "run.paused", "user.message", "run.resumed", "run.finished"]  # fmt: skip
    assert [e[0] for e in got] == list(range(1, len(got) + 1))

    r = ask(service, ns, "HOLD", 202, wait_s=0)
    run = f"/namespaces/{ns}/runs/{r['id']}"
    is_("running")
    service.call("POST", f"{run}/control", {"action": "stop"})
    done = service.call("GET", run, params={"wait_s": 30})
    assert (done["status"], done["error"]) == ("canceled", "stopped by user")
    go.set()


def test_a_failure_is_told_in_words_without_the_key(service, oce, ns):
    r = ask(service, ns, "BROKE")
    assert r["status"] == "failed" and r["error"] and OPENAI_KEY not in json.dumps(r)
    assert OPENAI_KEY not in (service.tmp / "svc.log").read_text()
    oce.down = True
    try:
        r = ask(service, ns, "Hello")
        assert r["status"] == "failed" and "cut off" in r["error"]
        saved = service.call("PUT", f"/namespaces/{ns}/agents/later", {"name": "Later"})
        assert saved["oce"]["synced"] is False and saved["oce"]["reason"]
        status = service.call("GET", "/status")
        assert status["ok"] is False and status["parts"]["postgres"] == "ok"
    finally:
        oce.down = False
    assert service.call("PUT", f"/namespaces/{ns}/agents/later", {"name": "Later"})["oce"]["synced"] is True


def test_synced_means_that_openclaw_enterprise_has_the_agent_as_it_is_saved(service, oce, ns):
    path, body = f"/namespaces/{ns}/agents/edited", {"name": "First", "instructions": "You work."}

    def seen() -> tuple[bool, bool]:
        one = service.call("GET", path)["oce"]
        (same,) = [
            a["oce"] for a in service.call("GET", f"/namespaces/{ns}/agents")["items"] if a["key"] == "edited"
        ]
        assert (one["synced"], one["reason"]) == (same["synced"], same["reason"])
        return one["synced"], bool(one["reason"])

    assert service.call("PUT", path, body)["oce"]["synced"] is True and seen() == (True, False)
    oce.down = True
    try:
        edit = service.call("PUT", path, body | {"name": "Second"})["oce"]
        assert edit["agent_id"] and edit["synced"] is False and edit["reason"] and seen() == (False, True)
    finally:
        oce.down = False
    edit = service.call("PUT", path, body | {"name": "Second"})["oce"]
    assert (edit["synced"], edit["reason"]) == (True, None) and seen() == (True, False)


def test_ask_tasks_pass_their_answers_on(service, oce, ns):
    g = service.group(
        ns,
        [
            task("plan", "Plan it", kind="ask"),
            task("build", "RUN: echo ok > done.txt", depends_on=["plan"]),
            task("tell", "Tell it", kind="ask", depends_on=["build", "plan"]),
        ],
        context="ISSUE-7",
    )
    done = service.ended(ns, g)
    assert done["status"] == "succeeded", done
    out = {t["key"]: t["output"] for t in done["tasks"]}
    assert "ISSUE-7" in out["plan"] and "Plan it" in out["plan"]
    assert "Plan it" in out["tell"] and "Tell it" in out["tell"]
    kinds = {
        t["key"]: service.call("GET", f"/namespaces/{ns}/runs/{t['run_id']}")["kind"] for t in done["tasks"]
    }
    assert kinds == {"plan": "ask", "build": "code", "tell": "ask"}
