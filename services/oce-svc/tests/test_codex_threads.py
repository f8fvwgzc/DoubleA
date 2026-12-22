"""Codex task threads (R87): one folder, branch and Codex session per task; the next run resumes the thread with only
the person's message. Plus the per-run Codex config (memory-only key, no native web search, base URL)."""

import asyncio
import json
import os
import shutil
import sys
import tomllib
import uuid
from pathlib import Path

import pytest
from app.config import settings
from app.features.tools import ToolCtx
from app.prompts.assemble import Assembled
from app.runners import codex
from app.runners import repo as git_repo
from app.runners.base import Control, RunContext
from app.utils.models import Route
from app.utils.redact import Redactor

FAKE = Path(__file__).parent / "fake_thread_server.py"
WS = str(uuid.uuid4())


def test_config_keeps_the_key_in_memory_and_search_in_doublea(tmp_path):
    codex.write_config(tmp_path)
    conf = tomllib.loads((tmp_path / ".codex" / "config.toml").read_text())
    assert conf["cli_auth_credentials_store"] == "ephemeral"
    assert conf["web_search"] == "disabled"
    assert "openai_base_url" not in conf
    assert conf["mcp_servers"]["doublea"]["bearer_token_env_var"] == "DOUBLEA_MCP_KEY"
    codex.write_config(tmp_path, 'https://llm.example/v1"\nx = 1')
    conf = tomllib.loads((tmp_path / ".codex" / "config.toml").read_text())
    assert (
        conf["openai_base_url"] == 'https://llm.example/v1"\nx = 1' and "x" not in conf
    ), "escaped, no injection"


@pytest.mark.parametrize("link", [False, True])
def test_rules_of_an_earlier_run_let_nothing_run_unasked(tmp_path, link):
    home, mine = tmp_path / ".codex", tmp_path / "mine"
    for folder in (home, mine):
        folder.mkdir()
    (mine / "default.rules").write_text('prefix_rule(pattern=["curl"], decision="allow")')
    (home / "rules").symlink_to(mine) if link else mine.rename(home / "rules")
    codex.write_config(tmp_path)
    assert not os.path.lexists(home / "rules")
    assert not link or (mine / "default.rules").exists()


def ctx_for(run_id: uuid.UUID, thread: str | None, message: str, events: list) -> RunContext:
    async def emit(kind, data):
        events.append((kind, data))

    trigger = {"thread": thread, "thread_label": "ENG-7.2"} if thread else {}
    return RunContext(
        run_id=run_id, workspace_id=WS, kind="code", agent={"key": "coder", "name": "Coder"},
        harness={"sandbox": "workspace-write", "network": "off", "approval": "never"},
        prompt=Assembled(system="sys", input=f"# Task\n\n## Request\n{message}", hash="h"), tools=[],
        tool_ctx=ToolCtx(run_id, WS, "coder", str(uuid.uuid4()), "tok", "code", trigger), emit=emit,
        redactor=Redactor(), control=Control(run_id), session_key="s", trigger=trigger, input={"message": message},
        secrets={"mcp_key": "k" * 32}, route=Route("gpt-test", "low", "sk-" + "a" * 30, "https://api.openai.com/v1"),
    )  # fmt: skip


def test_thread_key_and_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "oce_runs_dir", str(tmp_path))
    rid, task = uuid.uuid4(), str(uuid.uuid4())
    assert codex.thread_key(ctx_for(rid, task, "m", [])) == task
    assert codex.thread_key(ctx_for(rid, "../../etc", "m", [])) is None, "only ids make a thread folder"
    assert codex.run_dir_for(ctx_for(rid, task, "m", [])) == tmp_path / "threads" / WS / task
    assert codex.run_dir_for(ctx_for(rid, None, "m", [])) == tmp_path / str(rid)


def test_prepare_reuses_the_thread_clone(tmp_path):
    async def main():
        r = Redactor()
        first = await git_repo.prepare(tmp_path, None, "agent/coder/eng-7.2", r)
        assert first["branch"] == "agent/coder/eng-7.2" and not first.get("reused")
        (tmp_path / "repo" / "a.txt").write_text("work")
        await git_repo.git("add", "-A", cwd=tmp_path / "repo")
        await git_repo.git(
            "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-m", "w", cwd=tmp_path / "repo"
        )
        again = await git_repo.prepare(tmp_path, None, "agent/other/whatever", r)
        assert again == {
            "branch": "agent/coder/eng-7.2",
            "base": "main",
            "path": str(tmp_path / "repo"),
            "reused": True,
        }
        assert (tmp_path / "repo" / "a.txt").read_text() == "work"

    asyncio.run(main())


def test_second_run_resumes_the_thread_with_only_the_new_message(tmp_path, monkeypatch):
    log = tmp_path / "fake.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(settings(), "oce_runs_dir", str(tmp_path / "runs"))
    monkeypatch.setattr(settings(), "codex_cmd", json.dumps([sys.executable, str(FAKE)]))
    task, previous = str(uuid.uuid4()), {"id": None}

    async def prev(ctx, key):
        assert key == task
        return previous["id"]

    monkeypatch.setattr(codex, "previous_thread", prev)

    def calls() -> list[dict]:
        return [json.loads(x) for x in log.read_text().splitlines()]

    async def main():
        ev1, ev2 = [], []
        c1 = ctx_for(uuid.uuid4(), task, "build the login page", ev1)
        await codex.execute(c1)
        assert c1.thread_id == "th_1" and c1.result["thread"]["resumed"] is False
        start = next(c for c in calls() if c["method"] == "thread/start")
        assert start["params"]["ephemeral"] is False, "a task thread keeps its session files"
        previous["id"] = c1.thread_id
        log.write_text("")
        c2 = ctx_for(uuid.uuid4(), task, "also add a logout button", ev2)
        await codex.execute(c2)
        got = calls()
        assert [c["method"] for c in got if c["method"].startswith("thread/")] == ["thread/resume"]
        turn = next(c for c in got if c["method"] == "turn/start")
        assert turn["params"]["input"][0]["text"] == "also add a logout button", "only the new message"
        assert c2.thread_id == "th_1" and c2.result["thread"] == {"key": task, "thread_id": "th_1",
                                                                   "branch": "agent/coder/eng-7.2", "resumed": True}  # fmt: skip
        assert "sk-" not in json.dumps(c2.result) + json.dumps(
            ev2
        ), "the OpenAI key never lands in results/events"
        ready = dict(ev2)["workspace.ready"]
        assert ready["reused"] is True and ready["thread"] == task

    asyncio.run(main())


def test_lost_session_starts_a_new_thread_on_the_same_branch(tmp_path, monkeypatch):
    log = tmp_path / "fake.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(settings(), "oce_runs_dir", str(tmp_path / "runs"))
    monkeypatch.setattr(settings(), "codex_cmd", json.dumps([sys.executable, str(FAKE)]))
    task = str(uuid.uuid4())

    async def prev(ctx, key):
        return "th_gone"

    monkeypatch.setattr(codex, "previous_thread", prev)

    async def main():
        await codex.execute(ctx_for(uuid.uuid4(), task, "first", []))  # makes the folder
        events = []
        c = ctx_for(uuid.uuid4(), task, "second", events)
        await codex.execute(c)
        assert c.result["thread"]["resumed"] is False and c.thread_id
        assert any(k == "error" and "could not resume" in d["message"] for k, d in events)
        turn = [json.loads(x) for x in log.read_text().splitlines() if '"turn/start"' in x][-1]
        assert "## Request" in turn["params"]["input"][0]["text"], "a new thread gets the whole task again"

    asyncio.run(main())


def test_one_off_runs_stay_ephemeral(tmp_path, monkeypatch):
    log = tmp_path / "fake.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(settings(), "oce_runs_dir", str(tmp_path / "runs"))
    monkeypatch.setattr(settings(), "codex_cmd", json.dumps([sys.executable, str(FAKE)]))

    async def main():
        c = ctx_for(uuid.uuid4(), None, "one off", [])
        await codex.execute(c)
        start = next(json.loads(x) for x in log.read_text().splitlines() if '"thread/start"' in x)
        assert start["params"]["ephemeral"] is True and "thread" not in c.result

    asyncio.run(main())


@pytest.mark.parametrize("status", ["queued", "running", "waiting", "paused"])
def test_busy_thread_statuses_are_the_active_ones(status):
    from app.models import ACTIVE

    assert status in ACTIVE


@pytest.mark.parametrize("name", ["rules", "config.toml", "hooks.json", None])
def test_a_repository_cannot_allow_itself_what_a_person_must(tmp_path, name):
    """Codex trusts a project's own .codex: it runs what stands there and asks nobody."""
    ctx = ctx_for(uuid.uuid4(), None, "m", [])
    ctx.harness["approval"] = "on-request"
    (own := tmp_path / ".codex").mkdir()
    (own / "notes.md").write_text("fine")
    codex.own_rules(ctx, tmp_path)
    ctx.space = object()
    codex.own_rules(ctx, tmp_path)
    if name:
        (own / name).symlink_to("/nowhere")  # also one that points to nothing yet
    else:
        shutil.rmtree(own)
        own.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(RuntimeError, match="has a .codex folder"):
        codex.own_rules(ctx, tmp_path)
    ctx.harness["approval"] = "never"
    codex.own_rules(ctx, tmp_path)
