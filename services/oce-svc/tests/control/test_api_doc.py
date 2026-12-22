"""The answers that docs/OCE-API.md shows have the fields that the service really sends."""

import json
import re
from pathlib import Path

from .conftest import task as a_task
from .test_approvals import answer, bill, waiting
from .test_authz import guarded
from .test_authz import policy as policy  # the fixture

DOC = (Path(__file__).resolve().parents[2] / "docs/OCE-API.md").read_text()
SHOWN = {
    name: json.loads(body)
    for name, body in re.findall(r"<!-- answer: ([a-z ]+) -->\n```json\n(.*?)```", DOC, re.S)
}


def test_the_answers_in_the_document_are_the_real_ones(service):
    ns = service.space()
    service.agent(ns, "coder")
    made = service.call("POST", "/clients", {"name": f"doc-{ns}", "scopes": ["run"], "namespaces": [ns]}, 201)
    group = service.group(
        ns, [{"key": "only", "title": "Only", "instructions": "ANSWER: ok", "agent": "coder"}]
    )
    done = service.ended(ns, group["id"])
    task = next(t for t in done["tasks"] if t["key"] == "only")
    real = {"namespace": service.call("GET", f"/namespaces/{ns}"), "client": made, "task group": done, "task": task,
            "agent": service.call("GET", f"/namespaces/{ns}/agents/coder"),
            "run": service.call("GET", f"/namespaces/{ns}/runs/{task['run_id']}")}  # fmt: skip
    hook = {"kind": "webhook", "url": f"{service.world}/hook", "secret": "s" * 32}
    real["channel"] = service.call("PUT", f"/namespaces/{ns}/channels/own", hook)
    timer = {"agent": "coder", "message": "Look", "every_s": 60, "channels": ["own"], "enabled": False}
    real["schedule"] = service.call("PUT", f"/namespaces/{ns}/schedules/daily", timer)
    others = {
        "status",
        "console",
        "bootstrap",
        "audit item",
        "authz check",
        "approval",
        "decision",
        "delivery",
        "message",
    }
    assert set(real) | others == set(SHOWN)
    for name, got in real.items():
        assert set(got) == set(SHOWN[name]), name
    for part in ("limits", "openai"):
        assert set(real["namespace"][part]) == set(SHOWN["namespace"][part]), part
    assert set(real["agent"]["oce"]) == set(SHOWN["agent"]["oce"])
    assert set(real["schedule"]["last"]) == set(SHOWN["schedule"]["last"])


def test_the_small_answers_too(service, policy):  # noqa: F811
    ns = guarded(service, policy)
    run = waiting(service, ns, service.group(ns, [a_task("pay", bill(f"a-person-{ns}"))]))["pay"]
    tool = {"agent": "coder", "action": "tool.call", "resource": "billing.create_invoice"}
    real = {
        "approval": run["approvals"][0], "decision": answer(service, ns, run, "accept"),
        "authz check": service.call("POST", f"/namespaces/{ns}/authz/check", tool),
        "audit item": service.call("GET", f"/namespaces/{ns}/audit", params={"action": "authz.tool"})["items"][-1],
        "status": service.call("GET", "/status"), "bootstrap": service.call("GET", "/bootstrap"),
    }  # fmt: skip
    for name, got in real.items():
        assert set(got) == set(SHOWN[name]), name
    assert set(real["approval"]["request"]) == set(SHOWN["approval"]["request"])
    assert set(real["audit item"]["detail"]) == set(SHOWN["audit item"]["detail"])
    for part in ("parts", "sandbox", "limits", "bootstrap"):
        assert set(real["status"][part]) == set(SHOWN["status"][part]), part
