"""A person decides: tool calls and commands that the authz-svc, or nobody, can allow."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from .conftest import rows, task
from .test_authz import INVOICE, asked, client, customers, guarded
from .test_authz import policy as policy  # the fixture
from .test_model_proxy import held


def bill(customer: str) -> str:
    return f'TOOL: {INVOICE} {{"customer": "{customer}"}}'


def waiting(service, ns: str, group: dict) -> dict[str, dict]:
    """Every run of the group, by task key, once all of them wait for a person."""
    path = f"/namespaces/{ns}/task-groups/{group['id']}"
    got = service.until(
        lambda: service.call("GET", path), lambda g: all(t["run_status"] == "waiting" for t in g["tasks"])
    )
    runs = {t["key"]: service.call("GET", f"/namespaces/{ns}/runs/{t['run_id']}") for t in got["tasks"]}
    return {
        k: service.until(
            lambda r=r: service.call("GET", f"/namespaces/{ns}/runs/{r['id']}"), lambda x: x["approvals"]
        )
        for k, r in runs.items()
    }


def answer(
    service, ns: str, run: dict, decision: str, want: int = 200, approval: str | None = None, key=None, **more
):
    path = f"/namespaces/{ns}/runs/{run['id']}/approvals/{approval or run['approvals'][0]['id']}"
    return service.call("POST", path, {"decision": decision, **more}, want, key)


def test_a_person_decides_about_a_tool_call(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    who = {k: f"a-person-{k}-{ns}" for k in ("yes", "always", "no", "never")}
    g = service.group(
        ns,
        [
            task("yes", bill(who["yes"])),
            task("always", f"{bill(who['always'])}\n{bill(who['always'])}"),
            task("no", bill(who["no"])),
            task("never", bill(who["never"])),
        ],
    )
    runs = waiting(service, ns, g)
    (a,) = runs["yes"]["approvals"]
    assert a["kind"] == "tool" and a["request"]["reason"] == "large amount"
    assert a["request"]["tool"] == "billing.create_invoice" and a["request"]["arguments"] == {
        "customer": who["yes"]
    }
    assert (
        service.call("GET", f"/namespaces/{ns}/runs/{runs['yes']['id']}", params={"wait_s": 60})["status"]
        == "waiting"
    )
    assert not customers(service) & set(who.values())

    _, read_key = client(service, "read")
    assert answer(service, ns, runs["yes"], "accept", 403, key=read_key)["error"]["code"] == "forbidden"
    assert answer(service, ns, runs["yes"], "maybe", 422)["error"]["code"] == "invalid_request"
    other = runs["no"]["approvals"][0]["id"]
    assert answer(service, ns, runs["yes"], "accept", 404, other)["error"]["code"] == "not_found"
    assert answer(service, service.space(), runs["yes"], "accept", 404)["error"]["code"] == "not_found"

    got = answer(service, ns, runs["yes"], "accept", user="ann")
    assert got == {"approval_id": a["id"], "decision": "accept"}
    for k, decision in (("always", "accept_for_run"), ("no", "decline"), ("never", "cancel")):
        answer(service, ns, runs[k], decision)
    done = service.ended(ns, g)
    states = {t["key"]: t["status"] for t in done["tasks"]}
    assert states == {"yes": "succeeded", "always": "succeeded", "no": "succeeded", "never": "canceled"}, done
    out = {
        t["key"]: [json.loads(x) for x in t["output"].splitlines()]
        for t in done["tasks"]
        if t["key"] != "never"
    }
    assert out["yes"][0]["status"] == 200 and [x["status"] for x in out["always"]] == [200, 200]  # asked once
    refused = "a person did not approve this action: do not try it again"
    assert out["no"] == [{"error": refused, "decision": "decline"}]
    assert customers(service) & set(who.values()) == {who["yes"], who["always"]}
    assert answer(service, ns, runs["yes"], "accept", 409)["error"]["code"] == "conflict"
    said = service.call("GET", f"/namespaces/{ns}/audit", params={"action": "run.approval"})["items"]
    assert {(x["detail"]["decision"], x["detail"]["user"]) for x in said} >= {
        ("accept", "ann"),
        ("decline", None),
    }
    text = service.call("GET", f"/namespaces/{ns}/runs/{runs['yes']['id']}/events")
    assert (
        text.index("event: approval.needed")
        < text.index("event: approval.resolved")
        < text.index("event: run.finished")
    )


def test_the_group_says_that_a_task_waits_for_a_person(service, policy):  # noqa: F811
    ns, who = guarded(service, policy), f"a-person-{uuid.uuid4().hex}"
    g = service.group(ns, [task("pay", bill(who))])
    path = f"/namespaces/{ns}/task-groups/{g['id']}"
    got = service.call("GET", path, params={"wait_s": 60})  # comes back for the approval, not after a minute
    (t,) = got["tasks"]
    assert (got["status"], t["status"], t["run_status"]) == ("running", "running", "waiting")
    run = waiting(service, ns, g)["pay"]
    answer(service, ns, run, "accept")
    service.ended(ns, g)
    said = service.call("GET", f"{path}/events")
    (line,) = [x for x in said.split("\n\n") if "event: task.approval_needed" in x]
    told = json.loads(line.split("data: ", 1)[1].splitlines()[0])
    assert (told["task"], told["run_id"], told["approval_id"]) == (
        "pay",
        run["id"],
        run["approvals"][0]["id"],
    )


def test_accept_for_run_is_for_the_same_arguments(service, policy):  # noqa: F811
    ns, a, b = guarded(service, policy), *(f"a-person-{x}-{uuid.uuid4().hex}" for x in "ab")
    g = service.group(ns, [task("pay", f"{bill(a)}\n{bill(a)}\n{bill(b)}")])
    answer(service, ns, first := waiting(service, ns, g)["pay"], "accept_for_run")
    path = f"/namespaces/{ns}/runs/{first['id']}"
    other = service.until(lambda: service.call("GET", path),
                          lambda r: r["approvals"] and r["approvals"][0]["id"] != first["approvals"][0]["id"])  # fmt: skip
    assert other["approvals"][0]["request"]["arguments"] == {"customer": b}
    answer(service, ns, other, "decline")
    assert service.ended(ns, g)["status"] == "succeeded"
    assert a in customers(service) and b not in customers(service)


def test_on_error_ask_puts_the_call_before_a_person(service, policy):  # noqa: F811
    ns = guarded(service, policy, on_error="ask", timeout_s=0.5)
    words = {
        "first": "odd-status",
        "second": "odd-json",
        "third": "too-slow",
    }  # the titles are asked about as well
    g = service.group(ns, [task(k, bill(f"{w}-{ns}")) for k, w in words.items()])
    runs = waiting(service, ns, g)
    assert "no answer within 0.5 s" in runs["third"]["approvals"][0]["request"]["reason"]
    for r, decision in zip(runs.values(), ("accept", "decline", "accept"), strict=True):
        answer(service, ns, r, decision)
    assert service.ended(ns, g)["status"] == "succeeded"
    assert {c for c in customers(service) if ns in c} == {f"odd-status-{ns}", f"too-slow-{ns}"}
    out = service.ended(ns, service.group(ns, [task("sure", bill(f"no-way-{ns}"))]))["tasks"][0]["output"]
    assert json.loads(out)["decision"] == "deny"  # a clear no is no
    e = service.call("POST", f"/namespaces/{ns}/agents/coder/ask", {"message": "odd-json"}, 403)["error"]
    assert e["code"] == "approval_required"


def test_commands_go_to_the_authz_svc_then_to_a_person(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    part, bare = guarded(service, policy, actions=["tool.call"]), service.space()
    service.agent(bare)
    for n in (ns, part, bare):
        service.call("PUT", f"/namespaces/{n}/sandboxes/asks", {"approval": "on-request"})
    g = service.group(
        ns,
        [
            task(
                "run",
                "APPROVE: make test\nAPPROVE: rm no-way\nAPPROVE: sudo a-person\nANSWER: end",
                sandbox="asks",
            )
        ],
    )
    run = waiting(service, ns, g)["run"]
    assert (
        run["approvals"][0]["kind"] == "command"
        and run["approvals"][0]["request"]["command"] == "sudo a-person"
    )
    answer(service, ns, run, "accept_for_run")
    assert service.ended(ns, g)["tasks"][0]["output"].splitlines() == [
        "accept",
        "decline",
        "acceptForSession",
        "end",
    ]
    first = next(q for q in asked(policy, ns) if q["action"]["name"] == "codex.command")
    assert first["resource"] == {"type": "command", "id": "make test"} and first["subject"]["id"] == "coder"
    assert first["context"]["request"]["command"] == "make test" and first["context"]["run_id"] == run["id"]

    for n, decision in ((part, "decline"), (bare, "accept")):  # nobody else is asked: a person decides
        g = service.group(n, [task("run", "APPROVE: no-way", sandbox="asks")])
        answer(service, n, waiting(service, n, g)["run"], decision)
        assert service.ended(n, g)["tasks"][0]["output"] == decision
    assert "codex.command" not in {q["action"]["name"] for q in asked(policy, part)}


def test_a_stop_ends_a_run_that_waits_for_a_person(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    g = service.group(ns, [task("wait", bill(f"a-person-{ns}"))])
    run = waiting(service, ns, g)["wait"]
    service.call("POST", f"/namespaces/{ns}/runs/{run['id']}/control", {"action": "stop"})
    assert service.ended(ns, g)["tasks"][0]["status"] == "canceled"
    after = service.call("GET", f"/namespaces/{ns}/runs/{run['id']}")
    assert (after["status"], after["approvals"]) == ("canceled", [])
    assert answer(service, ns, run, "accept", 409)["error"]["code"] == "conflict"
    assert f"a-person-{ns}" not in customers(service)


def test_a_stopped_run_has_no_open_command_approval(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("wait", "APPROVE: make")])
    run = waiting(service, ns, g)["wait"]
    service.call("POST", f"/namespaces/{ns}/runs/{run['id']}/control", {"action": "stop"})
    service.ended(ns, g)
    assert service.call("GET", f"/namespaces/{ns}/runs/{run['id']}")["approvals"] == []
    said = service.call("GET", f"/namespaces/{ns}/runs/{run['id']}/events")
    assert said.index("event: approval.resolved") < said.index("event: run.finished")


@pytest.mark.parametrize("what", ["command", "tool"])
def test_a_pause_closes_the_open_approval(service, policy, what):  # noqa: F811
    """The turn is interrupted, so nobody needs to decide; after `resume` the run works, it does not wait."""
    ns, who = guarded(service, policy), f"a-person-{uuid.uuid4().hex}"
    service.call("PUT", f"/namespaces/{ns}/sandboxes/asks", {"approval": "on-request"})
    g = service.group(
        ns, [task("wait", "APPROVE: a-person" if what == "command" else bill(who), sandbox="asks")]
    )
    run = waiting(service, ns, g)["wait"]
    path = f"/namespaces/{ns}/runs/{run['id']}"
    assert run["approvals"][0]["kind"] == what

    def now(status: str) -> dict:
        return service.until(lambda: service.call("GET", path), lambda r: r["status"] == status, 10)

    service.call("POST", f"{path}/control", {"action": "pause"})
    assert now("paused")["approvals"] == []
    assert answer(service, ns, run, "accept", 409)["error"]["code"] == "conflict"
    service.call("POST", f"{path}/message", {"text": "SLEEP: 2\nANSWER: went on"})
    service.call("POST", f"{path}/control", {"action": "resume"})
    assert now("running")["approvals"] == []
    assert service.ended(ns, g)["tasks"][0]["output"].endswith("went on") and who not in customers(service)
    said = service.call("GET", f"{path}/events")
    assert said.index("event: approval.resolved") < said.index("event: run.resumed")


def test_a_run_waits_until_its_last_approval_is_decided(service, policy):  # noqa: F811
    ns = guarded(service, policy)

    def call(key: str, customer: str) -> int:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": INVOICE, "arguments": {"customer": customer}}}  # fmt: skip
        return httpx.post(
            f"{service.base}/mcp", json=body, headers={"authorization": f"Bearer {key}"}, timeout=60
        ).status_code

    with ThreadPoolExecutor(2) as pool, held(service, ns) as (key, rid):
        calls = [pool.submit(call, key, f"a-person-{i}-{ns}") for i in range(2)]
        run = service.until(
            lambda: service.call("GET", f"/namespaces/{ns}/runs/{rid}"), lambda r: len(r["approvals"]) == 2
        )
        answer(service, ns, run, "accept")
        service.until(lambda: [c.done() for c in calls], any)
        now = service.call("GET", f"/namespaces/{ns}/runs/{rid}")
        assert (len(now["approvals"]), now["status"]) == (1, "waiting")


def test_a_decision_is_taken_when_the_call_answers(service, policy):  # noqa: F811
    """Who decides and then waits for the run does not get the old `waiting` back (T34); a long name is fine (R35)."""
    ns, who = guarded(service, policy), "u" * 200
    g = service.group(ns, [task("pay", f"{bill(f'a-person-{ns}')}\nSLEEP: 1\nANSWER: paid")])
    run = waiting(service, ns, g)["pay"]
    answer(service, ns, run, "accept", user=who)
    got = service.call("GET", f"/namespaces/{ns}/runs/{run['id']}", params={"wait_s": 30})
    assert (got["status"], got["approvals"]) == ("succeeded", []) and got["output"].endswith("paid")
    (row,) = rows(service, "SELECT decided_by FROM oce.approvals WHERE run_id = $1", uuid.UUID(run["id"]))
    assert row["decided_by"] == who[:80]


def test_an_authzen_answer_can_ask_for_a_person(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    what = {
        "agent": "coder",
        "resource": "billing.create_invoice",
        "context": {"arguments": {"customer": "authzen-ask"}},
    }
    assert service.call("POST", f"/namespaces/{ns}/authz/check", what)["decision"] == "ask"


def test_a_check_of_a_command_asks_what_a_run_asks(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    service.ended(ns, service.group(ns, [task("run", "APPROVE: make test")]))
    service.call(
        "POST",
        f"/namespaces/{ns}/authz/check",
        {"agent": "coder", "action": "codex.command", "resource": "make test"},
    )
    run, check = (q["resource"] for q in asked(policy, ns) if q["action"]["name"] == "codex.command")
    assert run == check
