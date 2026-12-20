"""What `/v1` shows of a run's events, and what an authz-svc sees of a command: one name for one thing (R91)."""

import uuid
from types import SimpleNamespace

import pytest
from app.control.runs import shown as sent
from app.control.runs import told
from app.features.authz import plain
from app.runners.codex import worked

SPACE = SimpleNamespace(id=uuid.uuid4())
STORED = f"coder-{SPACE.id.hex[-12:]}"


@pytest.mark.parametrize(("type_", "data", "shown"), [
    ("run.queued", {"agent": STORED, "kind": "chat", "runner": "oce"}, {"agent": "coder", "kind": "ask"}),
    ("run.queued", {"agent": STORED, "kind": "code", "runner": "codex"}, {"agent": "coder", "kind": "code"}),
    ("agent.deploying", {"agent_key": STORED, "model": "m"}, {"agent": "coder", "model": "m"}),
    ("tool.call", {"call_id": "c", "name": "billing__get_invoice", "arguments": '{"id": "42"}'},
     {"call_id": "c", "name": "billing.get_invoice", "arguments": {"id": "42"}}),
    ("tool.call", {"item_id": "i", "name": "web_search", "arguments": {"q": "x"}, "ok": False, "result": None},
     {"call_id": "i", "name": "web_search", "arguments": {"q": "x"}}),
    ("tool.result", {"call_id": "c", "name": "billing__get_invoice", "ok": True, "result": {"status": 200}},
     {"call_id": "c", "name": "billing.get_invoice", "ok": True, "result": {"status": 200}}),
    ("approval.resolved", {"approval_id": "a", "decision": "acceptForSession"}, {"approval_id": "a", "decision": "accept_for_run"}),
    ("approval.resolved", {"approval_id": "a", "decision": "decline"}, {"approval_id": "a", "decision": "decline"}),
    ("task.started", {"task": "a"}, {"task": "a"}),
    ("run.finished", {"status": "canceled", "error": "x"}, {"output": "", "result": {}, "status": "canceled", "error": "x"}),
])  # fmt: skip
def test_events_use_the_names_of_the_api(type_, data, shown):
    before = dict(data)
    assert told(SPACE, {"seq": 3, "type": type_, "data": data}) == {"seq": 3, "type": type_, "data": shown}
    assert data == before, "the stored event stays as it is"


def test_the_start_of_a_run_shows_its_tools_and_nothing_internal():
    data = {
        "agent_key": STORED,
        "model": "m",
        "effort": "low",
        "tools": ["billing__pay"],
        "prompt_hash": "x",
        "layers": [],
    }
    shown = told(SPACE, {"seq": 1, "type": "run.started", "data": data})["data"]
    assert shown == {"agent": "coder", "model": "m", "effort": "low", "requested_model": None, "requested_effort": None,
                     "tools": ["billing.pay"]}  # fmt: skip


@pytest.mark.parametrize("text", ['{"a": NaN}', '{"a": 1e999}', "[" * 100_000, "no json"])
def test_arguments_that_are_no_json_stay_text(text):
    ev = {"seq": 1, "type": "tool.call", "data": {"call_id": "c", "name": "x", "arguments": text}}
    assert told(SPACE, ev)["data"]["arguments"] == text


def test_an_event_that_cannot_be_read_does_not_end_the_stream():
    assert sent(SPACE, {"seq": 7, "type": "run.started", "data": {}}) == {
        "seq": 7,
        "type": "run.started",
        "data": {},
    }


@pytest.mark.parametrize(("command_line", "command"), [
    ("/bin/bash -lc 'npm publish'", "npm publish"), ("/bin/zsh -lc ls", "ls"), ("bash -c 'a && b; c'", "a && b; c"),
    ("""/bin/bash -lc 'echo '"'"'hi'"'"''""", "echo 'hi'"), ("/bin/bash -lc 'bash -c x'", "bash -c x"),
    ("npm publish", "npm publish"), ("/bin/bash -lc 'a' b", "/bin/bash -lc 'a' b"), ("python -c 'x'", "python -c 'x'"),
    ("echo 'open", "echo 'open"), ("/usr/bin/bash -lc ls", "ls"),
    ("/work/repo/bash -lc 'npm test'", "/work/repo/bash -lc 'npm test'")])  # fmt: skip
def test_the_authz_svc_gets_the_command_without_codexs_shell(command_line, command):
    assert plain(command_line) == command


def test_a_refused_tool_call_did_not_work():
    said = lambda text: {"result": {"content": [{"type": "text", "text": text}]}, "error": None}  # noqa: E731
    assert worked(said('{"status": 200, "data": {}}')) and worked(said("plain text")) and worked(said("[1]"))
    assert worked({"result": None}) and worked({"result": {"content": []}})
    assert not worked(said('{"error": "not allowed", "decision": "deny"}'))
    assert not worked({"error": {"message": "x"}}) and not worked({"status": "failed"})
