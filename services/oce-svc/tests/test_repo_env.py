"""git of DoubleA's code runs (runners/repo.py) runs in a checkout that an agent wrote: it gets no key of oce-svc, and
nothing that the agent left there runs on the host."""

import asyncio
from pathlib import Path

import pytest
from app.runners import repo
from app.utils.redact import Redactor

from .test_workspace_hostile import nest


def test_git_does_not_get_the_keys_of_the_process(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-the-process")
    monkeypatch.setenv("OCE_PG_PASSWORD", "pg-of-the-process")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")

    async def seen(env: dict | None) -> str:
        return await repo.git("env", cwd=tmp_path, env=env)

    async def main():
        await repo.git("init", cwd=tmp_path)
        await repo.git("config", "alias.env", "!env", cwd=tmp_path)
        return await seen(None), await seen(repo.auth_env("gh-token"))

    plain, push = asyncio.run(main())
    assert "of-the-process" not in plain + push and "PATH=" in plain
    assert "GIT_CONFIG_KEY_0=http.https://github.com/.extraheader" in push and "proxy.example" in push
    assert "extraheader" not in plain, "only a clone and a push get the token"


class Thread:
    """A task thread (R87): its runs work in one folder, one after the other."""

    def __init__(self, root: Path):
        self.dir, self.repo, self.info = root / "run", root / "run/repo", {}

    def prepare(self) -> None:
        self.info = asyncio.run(repo.prepare(self.dir, None, "agent/coder/1", Redactor()))

    def finish(self) -> dict:
        who = ("Coder", "coder@agents.doublea.local")
        return asyncio.run(repo.finish(self.dir, None, self.info, "Work", "", who, Redactor()))

    def files(self) -> list[str]:
        return asyncio.run(repo.git("ls-tree", "-r", "--name-only", "HEAD", cwd=self.repo)).split()


def test_a_nested_repository_runs_nothing_on_the_host(tmp_path):
    marker, t = tmp_path / "ran-on-the-host", Thread(tmp_path)
    t.prepare()
    sub = nest(t.repo, marker)
    for text in ("y", "z"):
        (sub / "f").write_text(text)
        out = t.finish()
        assert out["changed"] and f"+{text}" in out["patch"] and out["branch"] == "agent/coder/1"
        t.prepare()
    assert "sub/f" in t.files() and not marker.exists()
    assert t.finish() == {"changed": False}


def test_a_nested_repository_that_stays_is_refused(tmp_path, monkeypatch):
    marker, t = tmp_path / "ran-on-the-host", Thread(tmp_path)
    t.prepare()
    nest(t.repo, marker)
    with monkeypatch.context() as m:
        m.setattr(repo, "unnest", lambda _: [])  # one that it does not know
        for _ in range(2):
            with pytest.raises(repo.RepoError, match="cannot be committed: sub"):
                t.finish()
    assert t.finish()["changed"] and "sub/f" in t.files() and not marker.exists()


def test_a_commit_whose_push_failed_comes_with_the_next_run(tmp_path, monkeypatch):
    """Codex finds its work done and changes nothing: it must still reach the pull request."""
    t, told = Thread(tmp_path), []
    t.prepare()
    (t.repo / "a.txt").write_text("A\n")

    async def no(*a):
        raise repo.RepoError("GitHub PR failed (500)")

    async def yes(*a):
        told.append(a)
        return "https://github.com/acme/shop/pull/1"

    async def main():
        gh = {"repo": "acme/shop", "token": "t"}
        await repo.git("init", "-q", "--bare", str(tmp_path / "bare"), cwd=tmp_path)
        await repo.git("remote", "add", "origin", str(tmp_path / "bare"), cwd=t.repo)

        async def end():
            return await repo.finish(t.dir, gh, t.info, "Work", "", ("Coder", "c@x"), Redactor())

        monkeypatch.setattr(repo, "open_pr", no)
        with pytest.raises(repo.RepoError):
            await end()
        monkeypatch.setattr(repo, "open_pr", yes)
        return await end(), await end()

    monkeypatch.setattr(repo, "auth_env", lambda *a: repo.environment({}))
    again, idle = asyncio.run(main())
    assert again["changed"] and again["pull_request"].endswith("/1") and idle == {"changed": False}
    assert len(told) == 1
