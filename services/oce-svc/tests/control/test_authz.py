"""The authz-svc: what it is asked, and what its answer does to starts, tool calls and commands."""

import json
import uuid

import pytest

from .conftest import task
from .test_services import Site, late, use

TOKEN, OTHER = "authz-token-1234567890", "installation-token-1234567890"
INVOICE = "billing__create_invoice"
WHY = "not for this team"
# A word of the question picks the answer; everything else is allowed.
ANSWERS = {
    "no-way": (200, {}, {"decision": False, "context": {"reason": WHY}}),
    "word-deny": (200, {}, {"decision": "deny", "reason": WHY}),
    "word-allow": (200, {}, {"decision": "allow"}),
    "a-person": (200, {}, {"decision": "ask", "context": {"reason": "large amount"}}),
    "authzen-ask": (200, {}, {"decision": False, "context": {"ask": True, "reason": "large amount"}}),
    "odd-status": (500, {}, {"decision": True}),
    "odd-json": (200, {}, "yes"),
    "odd-number": (200, {}, {"decision": 1}),
    "odd-word": (200, {}, {"decision": "true"}),
    "odd-list": (200, {}, [True]),
    "odd-redirect": (307, {"location": "/evaluation"}, {"decision": True}),
}
ODD = [k for k in ANSWERS if k.startswith("odd")]


def decide(req: dict):
    if "too-slow" in req["body"]:
        late.wait(20)
    return next((a for word, a in ANSWERS.items() if word in req["body"]), (200, {}, {"decision": True}))


@pytest.fixture(scope="module")
def policy():
    late.clear()
    with Site(decide) as s:
        yield s
        late.set()


def asked(policy: Site, ns: str) -> list[dict]:
    """The questions about this namespace, each with its headers."""
    out = [json.loads(r["body"]) | {"path": r["target"], "headers": r["headers"]} for r in policy.got]
    return [q for q in out if q["subject"]["properties"]["namespace"] == ns]


def guarded(service, policy: Site, **authz) -> str:
    """A namespace with its own authz-svc, the billing service and an agent that may use it."""
    ns = service.space(authz={"url": f"{policy.url}/own", "token": TOKEN, **authz}, labels={"team": "a"})
    service.billing(ns)
    service.agent(ns, tools=["billing.*"])
    return ns


def client(service, *scopes: str) -> tuple[str, str]:
    """(name, key) of a new API client."""
    made = service.call(
        "POST", "/clients", {"name": f"svc-{uuid.uuid4().hex[:8]}", "scopes": list(scopes)}, 201
    )
    return made["name"], made["key"]


def customers(service) -> set[str]:
    """Whom the billing service got an invoice for."""
    return {x["path"].rpartition("/")[2] for x in service.seen("billing")}


def test_what_the_authz_svc_is_asked(service, policy):
    ns, (name, key) = guarded(service, policy), client(service, "run")
    steps = f'TOOL: {INVOICE} {{"customer": "acme", "amount": 5}}'
    g = service.call(
        "POST",
        f"/namespaces/{ns}/task-groups",
        {"name": "Work", "user": "ann", "metadata": {"issue": "X-1"}, "tasks": [task("pay", steps)]},
        201,
        key,
    )
    run = service.ended(ns, g)["tasks"][0]["run_id"]
    ask = {"message": "How much?", "user": "ann", "metadata": {"issue": "X-1"}, "wait_s": 10}
    asking = service.call("POST", f"/namespaces/{ns}/agents/coder/ask", ask, key=key)
    group, tool, start = asked(policy, ns)
    space = {
        "namespace": ns,
        "namespace_id": service.call("GET", f"/namespaces/{ns}")["id"],
        "labels": {"team": "a"},
    }
    who = {"type": "client", "id": name, "properties": {**space, "user": "ann"}}
    assert group["subject"] == start["subject"] == who
    assert group["action"] == {"name": "task_group.create"} and group["resource"] == {
        "type": "namespace",
        "id": ns,
    }
    one = {
        "key": "pay",
        "title": "pay",
        "agent": "coder",
        "kind": "code",
        "repository": None,
        "sandbox": None,
    }
    assert group["context"] == {"user": "ann", "operation": "create", "task_group": None, "name": "Work",
                                "metadata": {"issue": "X-1"}, "tasks": [one]}  # fmt: skip

    assert tool["subject"] == {"type": "agent", "id": "coder", "properties": {**space, "name": "Coder"}}
    assert tool["action"] == {"name": "tool.call"} and tool["resource"] == {
        "type": "tool",
        "id": "billing.create_invoice",
    }
    assert tool["context"] == {
        "run_id": run,
        "kind": "code",
        "client": name,
        "user": "ann",
        "conversation": None,
        "task_group": g["id"],
        "task": "pay",
        "metadata": {"issue": "X-1"},
        "arguments": {"customer": "acme", "amount": 5},
    }

    assert start["action"] == {"name": "run.start"} and start["resource"] == {"type": "agent", "id": "coder"}
    assert start["context"] == {
        "user": "ann",
        "message": "How much?",
        "metadata": {"issue": "X-1"},
        "run_id": asking["id"],
    }
    for q in (group, tool, start):
        assert q["headers"]["authorization"] == f"Bearer {TOKEN}" and q["path"] == "/own"
    assert len({q["headers"]["x-request-id"] for q in (group, tool, start)}) == 3


def test_a_refused_call_never_reaches_the_service(service, policy):
    ns = guarded(service, policy)
    names = [f"{w}-{ns}" for w in ("no-way", "word-deny", "word-allow", "acme")]
    no, deny, allow, acme = use(service, ns, *((INVOICE, {"customer": c}) for c in names))
    assert no == deny == {"error": f"not allowed: {WHY}", "decision": "deny"}
    assert allow["status"] == acme["status"] == 200
    assert customers(service) & set(names) == set(names[2:])
    log = service.call("GET", f"/namespaces/{ns}/audit", params={"action": "authz.tool.call"})["items"]
    assert [x["outcome"] for x in log] == ["allow", "allow", "deny", "deny"]  # newest first
    assert (log[-1]["actor"], log[-1]["target"]) == ("agent:coder", "billing.create_invoice")
    assert log[-1]["detail"]["reason"] == WHY and TOKEN not in json.dumps(log)


def test_a_start_that_is_not_allowed_makes_nothing(service, policy):
    ns = guarded(service, policy)
    groups, ask = f"/namespaces/{ns}/task-groups", f"/namespaces/{ns}/agents/coder/ask"
    for word, code, text in (
        ("no-way", "denied_by_authz", WHY),
        ("a-person", "approval_required", "large amount"),
        ("odd-status", "denied_by_authz", "answered 500"),
    ):
        for path, body in (
            (groups, {"name": word, "tasks": [task("one", "ANSWER: x")]}),
            (ask, {"message": word}),
        ):
            e = service.call("POST", path, body, 403)["error"]
            assert e["code"] == code and text in e["message"], e
    assert (
        service.call("GET", groups)["items"] == service.call("GET", f"/namespaces/{ns}/runs")["items"] == []
    )
    service.call(
        "POST", ask, {"message": "no-way"}, 403, headers={"Idempotency-Key": "k"}
    )  # a refusal is not kept
    assert service.call("POST", ask, {"message": "fine", "wait_s": 10}, headers={"Idempotency-Key": "k"})[
        "id"
    ]


def test_no_usable_answer_means_no(service, policy):
    ns = guarded(service, policy, timeout_s=0.5)
    names = [f"{w}-{ns}" for w in [*ODD, "too-slow"]]
    out = dict(
        zip([*ODD, "too-slow"], use(service, ns, *((INVOICE, {"customer": c}) for c in names)), strict=True)
    )
    assert all(
        x["decision"] == "deny" and x["error"].startswith("not allowed: authz-svc") for x in out.values()
    ), out
    assert "answered 500 without a decision" in out["odd-status"]["error"]
    assert "answered 307 without a decision" in out["odd-redirect"]["error"]
    assert "did not answer with JSON" in out["odd-json"]["error"]
    assert "no answer within 0.5 s" in out["too-slow"]["error"]
    assert not customers(service) & set(names)
    with Site(decide) as gone:
        pass
    service.call("PUT", f"/namespaces/{ns}/authz", {"url": gone.url, "token": TOKEN})
    e = service.call("POST", f"/namespaces/{ns}/agents/coder/ask", {"message": "x"}, 403)["error"]
    assert e["code"] == "denied_by_authz" and "not reachable" in e["message"]


def test_the_namespaces_own_authz_svc_decides_before_the_installations(service, policy):
    own, bare = guarded(service, policy), service.space()
    service.agent(bare)
    url = f"{policy.url}/installation"
    service.stop()
    service.start(AUTHZ_URL=url, AUTHZ_TOKEN=OTHER, AUTHZ_ON_ERROR="ask")
    try:
        ask = {"message": "x", "wait_s": 10}
        for ns in (own, bare):
            service.call("POST", f"/namespaces/{ns}/agents/coder/ask", ask)
        (mine,), (theirs,) = asked(policy, own), asked(policy, bare)
        assert (mine["path"], mine["headers"]["authorization"]) == ("/own", f"Bearer {TOKEN}")
        assert (theirs["path"], theirs["headers"]["authorization"]) == ("/installation", f"Bearer {OTHER}")
        seen = service.call("GET", f"/namespaces/{bare}")["authz"]
        assert (seen["source"], seen["url"], seen["token_set"]) == ("installation", url, True)
        assert service.call("GET", "/status")["authz_configured"] is True

        e = service.call("POST", f"/namespaces/{bare}/agents/coder/ask", {"message": "odd-status"}, 403)[
            "error"
        ]
        assert e["code"] == "approval_required"  # AUTHZ_ON_ERROR
        service.call("DELETE", f"/namespaces/{own}/authz", want=204)
        service.call("POST", f"/namespaces/{own}/agents/coder/ask", ask)
        assert asked(policy, own)[-1]["headers"]["authorization"] == f"Bearer {OTHER}"
    finally:
        service.stop()
        service.start()
    n = len(asked(policy, bare))
    service.call("POST", f"/namespaces/{bare}/agents/coder/ask", {"message": "no-way", "wait_s": 10})
    assert len(asked(policy, bare)) == n  # nobody is asked any more


def test_only_the_chosen_actions_are_asked_about(service, policy):
    ns = guarded(service, policy, actions=["tool.call"])
    service.ended(ns, service.group(ns, [task("no-way", f'TOOL: {INVOICE} {{"customer": "acme"}}')]))
    assert [q["action"]["name"] for q in asked(policy, ns)] == ["tool.call"]


def test_settings_keep_the_token_to_themselves(service, policy):
    ns, (_, key) = guarded(service, policy), client(service, "run", "configure")
    path, url = f"/namespaces/{ns}/authz", f"{policy.url}/own"
    shown = service.call("PUT", path, {"url": url, "timeout_s": 2})  # no token: the stored one is kept
    assert (shown["source"], shown["token_set"], shown["on_error"], shown["timeout_s"]) == (
        "namespace",
        True,
        "deny",
        2,
    )
    ask = {"message": "x", "wait_s": 10}
    service.call("POST", f"/namespaces/{ns}/agents/coder/ask", ask)
    assert asked(policy, ns)[-1]["headers"]["authorization"] == f"Bearer {TOKEN}"
    assert service.call("PUT", path, {"url": f"{policy.url}/new"})["token_set"]  # the same host
    service.call("POST", f"/namespaces/{ns}/agents/coder/ask", ask)
    assert asked(policy, ns)[-1]["path"] == "/new"
    assert asked(policy, ns)[-1]["headers"]["authorization"] == f"Bearer {TOKEN}"

    for wrong in (
        {"on_error": "allow"},
        {"url": "http://10.0.0.1/x"},
        {"url": "nothing"},
        {"timeout_s": 0},
        {"actions": ["x"]},
    ):
        assert (
            service.call("PUT", path, {"url": url} | wrong, 422)["error"]["code"] == "invalid_request"
        ), wrong
    for method, body in (("PUT", {"url": url}), ("DELETE", None)):
        assert service.call(method, path, body, 403, key)["error"]["code"] == "forbidden"
    body = {"key": f"team-{uuid.uuid4().hex[:8]}", "authz": {"url": url}}
    assert service.call("POST", "/namespaces", body, 403, key)["error"]["code"] == "forbidden"
    everywhere = [service.call("GET", f"/namespaces/{ns}{p}") for p in ("", "/audit")]
    assert TOKEN not in json.dumps(everywhere) + (service.tmp / "svc.log").read_text()


def test_a_check_of_a_start_asks_what_a_start_asks(service, policy):
    ns, (name, key) = guarded(service, policy), client(service, "run", "configure")
    starts = (
        ("run.start", "agents/coder/ask", {"message": "x", "user": "ann"}),
        (
            "task_group.create",
            "task-groups",
            {"name": "W", "user": "ann", "tasks": [task("one", "ANSWER: x")]},
        ),
    )
    for action, path, body in starts:
        service.http.post(f"/namespaces/{ns}/{path}", json=body, headers={"x-api-key": key})
        what = {"agent": "coder", "action": action, "context": {"user": "ann"}}
        assert service.call("POST", f"/namespaces/{ns}/authz/check", what, key=key)["decision"] == "allow"
        real, check = (q for q in asked(policy, ns) if q["action"]["name"] == action)
        assert (check["subject"], check["resource"]) == (real["subject"], real["resource"])
        assert check["subject"]["id"] == name and check["context"] == {"user": "ann", "check": True}


def test_a_check_answers_like_a_run_and_does_nothing(service, policy):
    ns, (_, run_key) = guarded(service, policy), client(service, "run")
    path, what = f"/namespaces/{ns}/authz/check", {"agent": "coder", "resource": "billing.create_invoice"}
    for word, want in (("acme", "allow"), ("no-way", "deny"), ("a-person", "ask"), ("odd-json", "deny")):
        got = service.call("POST", path, what | {"context": {"arguments": {"customer": f"{word}-{ns}"}}})
        assert (got["decision"], got["source"]) == (want, "namespace"), got
    last = asked(policy, ns)[-1]
    assert (
        last["resource"] == {"type": "tool", "id": "billing.create_invoice"}
        and last["subject"]["id"] == "coder"
    )
    n = len(asked(policy, ns))
    got = service.call("POST", path, what | {"resource": "shop.delete"})
    assert (got["decision"], got["source"]) == ("deny", "agent") and len(asked(policy, ns)) == n
    assert service.call("POST", path, what | {"agent": "ghost"}, 404)["error"]["code"] == "not_found"
    assert service.call("POST", path, what | {"action": "fly"}, 422)["error"]["code"] == "invalid_request"
    assert service.call("POST", path, what, 403, run_key)["error"]["code"] == "forbidden"
    assert (
        not [c for c in customers(service) if ns in c]
        and not service.call("GET", f"/namespaces/{ns}/runs")["items"]
    )
    bare = service.space()
    service.agent(bare, "coder", tools=["web_search"])
    got = service.call(
        "POST", f"/namespaces/{bare}/authz/check", {"agent": "coder", "resource": "web_search"}
    )
    assert (got["decision"], got["source"]) == ("allow", "none")


def test_adding_tasks_is_asked_like_creating_them(service, policy):
    ns = guarded(service, policy)
    g = service.ended(ns, service.group(ns, [task("one", "ANSWER: x")]))
    e = service.call(
        "POST", f"/namespaces/{ns}/task-groups/{g['id']}/tasks", {"tasks": [task("no-way", "ANSWER: x")]}, 403
    )
    assert e["error"]["code"] == "denied_by_authz"


def test_running_a_task_again_is_asked_like_creating_it(service, policy):
    ns = guarded(service, policy)
    g = service.ended(ns, service.group(ns, [task("bad", "FAIL"), task("next", "ANSWER: x", depends_on=["bad"]),
                                             task("seen", "ANSWER: x", review="person")]))  # fmt: skip
    path = f"/namespaces/{ns}/task-groups/{g['id']}/tasks"
    for what, body in (("bad/retry", {}), ("seen/review", {"decision": "rework", "feedback": "more"})):
        e = service.call("POST", f"{path}/{what}", body | {"user": "no-way"}, 403)
        assert e["error"]["code"] == "denied_by_authz"
        service.call("POST", f"{path}/{what}", body | {"user": "ann"})
        q = [q for q in asked(policy, ns) if q["action"]["name"] == "task_group.create"][-1]
        assert q["subject"]["properties"]["user"] == "ann"
        assert q["context"]["task_group"] == g["id"]
        assert [t["key"] for t in q["context"]["tasks"]] == (
            ["bad", "next"] if what.startswith("bad") else ["seen"]
        )


def test_the_authz_svc_learns_when_arguments_were_cut(service, policy):
    ns = guarded(service, policy)
    path, what = f"/namespaces/{ns}/authz/check", {"agent": "coder", "resource": "billing.create_invoice"}
    got = service.call("POST", path, what | {"context": {"arguments": {"to": [*(["ok"] * 100), "no-way"]}}})
    sent = asked(policy, ns)[-1]["context"]
    assert got["decision"] == "allow" and "no-way" not in json.dumps(sent) and sent["truncated"] is True
    service.call("POST", path, what | {"context": {"arguments": {"to": ["ok"]}}})
    assert "truncated" not in asked(policy, ns)[-1]["context"]


def test_a_task_that_asks_an_agent_is_judged_like_a_question(service, policy):
    """Who may not ask an agent cannot do so by way of a task group."""
    ns = guarded(service, policy, actions=["run.start"])
    tasks = [
        task("fine", "Hello"),
        task("ask-1", "How much?", kind="ask"),
        task("ask-2", "no-way", kind="ask"),
    ]
    path = f"/namespaces/{ns}/task-groups"
    refused = service.call("POST", path, {"name": "W", "user": "ann", "tasks": tasks}, 403)["error"]
    assert (refused["code"], refused["message"]) == ("denied_by_authz", WHY)
    assert service.call("GET", path)["items"] == []
    seen = {q["context"]["task"]: q for q in asked(policy, ns)}
    assert set(seen) == {"ask-1", "ask-2"} and seen["ask-1"]["resource"] == {"type": "agent", "id": "coder"}
    assert seen["ask-1"]["context"] == {"user": "ann", "operation": "create", "task_group": None, "metadata": {},
                                        "task": "ask-1", "title": seen["ask-1"]["context"]["title"],
                                        "message": "How much?", "context": "", "feedback": ""}  # fmt: skip


def test_the_authz_svc_sees_all_that_a_question_by_way_of_a_task_holds(service, policy):
    ns = guarded(service, policy, actions=["run.start"])
    path, hidden = f"/namespaces/{ns}/task-groups", [{"context": "no-way"}, {"tasks": [{"title": "no-way"}]}]
    for more in hidden:
        tasks = [task("ask-1", "Answer it", kind="ask", review="person") | t for t in more.get("tasks", [{}])]
        body = {"name": "W", "context": more.get("context", ""), "tasks": tasks}
        assert service.call("POST", path, body, 403)["error"]["code"] == "denied_by_authz", more
    g = service.ended(ns, service.group(ns, [task("ask-1", "Answer it", kind="ask", review="person")]))
    at = f"{path}/{g['id']}/tasks/ask-1/review"
    service.call("POST", at, {"decision": "rework", "feedback": "no-way"}, 403)
    last = asked(policy, ns)[-1]["context"]
    assert (last["operation"], last["feedback"], last["task_group"]) == ("rework", "no-way", g["id"])
