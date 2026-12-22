"""What others push to a task's branch, like a reviewer's commit, reaches the task and those that build on it (R91)."""

import asyncio
import json
import shutil

import pytest
from app.config import settings
from app.runners import workspace
from app.runners.repo import RepoError

from .git_server import GitHost
from .test_workspace import TOKEN, Job, repo_of

SHOP, BRANCH = "acme/shop", "agent/coder/a"
START = {"app.py": "1\n", "same.txt": "start\n"}


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "oce_egress_allow_hosts", "127.0.0.1")
    with GitHost(tmp_path / "host") as h:
        yield h


@pytest.fixture
def gh(host) -> dict:
    return repo_of(host.repo(SHOP, START, TOKEN), TOKEN)


@pytest.fixture
def a(tmp_path, gh) -> Job:
    """A task that pushed its branch."""
    return Job(tmp_path, "a", gh=gh).do({"a.txt": "A\n", "same.txt": "mine\n"})


def log(host, branch: str = BRANCH) -> str:
    return host.git("log", "--format=%s", branch, cwd=host.root / f"bare/{SHOP}.git")


# ---- the task runs again ----
def test_a_rework_goes_on_from_the_reviewers_commit(host, a):
    host.review(SHOP, BRANCH, {"review.txt": "R\n", "a.txt": "A, reviewed\n"})
    info = a.prepare()
    assert info["reused"] and info["conflicts"] == [] and (a.repo / "a.txt").read_text() == "A, reviewed\n"
    (a.repo / "more.txt").write_text("M\n")
    assert a.finish()["pushed"] and a.out["commit"] == a.git("rev-parse", "HEAD").strip()
    assert host.show(SHOP, BRANCH).split() == ["a.txt", "app.py", "more.txt", "review.txt", "same.txt"]
    assert "review" in log(host).split("\n"), "the reviewer's commit is still there"


def test_a_commit_that_comes_while_the_task_works(host, a):
    a.prepare()
    (a.repo / "more.txt").write_text("M\n")
    host.review(SHOP, BRANCH, {"review.txt": "R\n"})
    assert a.finish()["pushed"]
    assert {"more.txt", "review.txt"} <= set(host.show(SHOP, BRANCH).split())


def test_what_a_failed_attempt_left_is_kept(host, a):
    a.prepare()
    (a.repo / "a.txt").write_text("half\n")
    (a.repo / "new.txt").write_text("N\n")
    host.review(SHOP, BRANCH, {"review.txt": "R\n", "same.txt": "reviewed\n"})
    assert a.prepare()["conflicts"] == [] and (a.repo / "a.txt").read_text() == "half\n"
    assert (a.repo / "same.txt").read_text() == "reviewed\n"
    assert a.finish()["pushed"] and {"new.txt", "review.txt"} <= set(host.show(SHOP, BRANCH).split())


def test_a_conflict_with_the_reviewer_is_told_to_the_agent(host, a):
    a.prepare()
    (a.repo / "same.txt").write_text("mine again\n")
    (a.repo / "a.txt").write_text("A2\n")
    host.review(SHOP, BRANCH, {"same.txt": "reviewed\n", "a.txt": None})
    assert a.prepare()["conflicts"] == ["a.txt", "same.txt"]
    assert a.prepare()["conflicts"] == ["a.txt", "same.txt"], "the agent never started"
    text = (a.repo / "same.txt").read_text()
    assert "<<<<<<< HEAD\nmine again\n" in text and "reviewed\n>>>>>>> origin/" in text
    with pytest.raises(RepoError, match="conflict markers: same.txt"):
        a.finish()
    assert host.show(SHOP, f"{BRANCH}:same.txt") == "reviewed\n"
    assert a.prepare()["conflicts"] == ["same.txt"]
    (a.repo / "same.txt").write_text("both\n")
    assert a.finish()["pushed"] and host.show(SHOP, f"{BRANCH}:same.txt") == "both\n"
    assert a.prepare()["conflicts"] == []


def test_a_conflict_at_the_end_waits_for_the_next_attempt(host, a):
    a.prepare()
    (a.repo / "same.txt").write_text("mine again\n")
    (a.repo / "a.txt").write_text("A2\n")
    host.review(SHOP, BRANCH, {"same.txt": "reviewed\n", "a.txt": None})
    with pytest.raises(RepoError, match=r"pushed to agent/coder/a .* a.txt, same.txt\. Retry the task"):
        a.finish()
    assert (a.repo / "same.txt").read_text() == "mine again\n" and a.git("status", "--porcelain") == ""
    assert a.prepare()["conflicts"] == ["a.txt", "same.txt"], "also the one without markers"
    (a.repo / "same.txt").write_text("both\n")
    assert a.finish()["pushed"] and host.show(SHOP, f"{BRANCH}:same.txt") == "both\n"


@pytest.mark.parametrize("cut", ["_join", "_had"])
def test_a_merge_that_was_cut_off_is_done_again(host, a, monkeypatch, cut):
    """Killed before or after the commit with the markers: nobody has written down that they are there."""
    a.prepare()
    (a.repo / "same.txt").write_text("mine again\n")
    host.review(SHOP, BRANCH, {"same.txt": "reviewed\n"})

    async def killed(repo, *_):
        if cut == "_join":
            await workspace.git("merge", f"origin/{BRANCH}", cwd=repo, ok=(0, 1))
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(workspace, cut, killed)
        with pytest.raises(asyncio.CancelledError):
            a.prepare()
    assert a.prepare()["conflicts"] == ["same.txt"] and a.git("status", "--porcelain") == ""
    assert "undo" not in json.loads((a.dir / workspace.KEPT).read_text())


def test_a_cut_merge_is_undone_only_once(host, a, monkeypatch):
    host.review(SHOP, BRANCH, {"review.txt": "R\n"})

    async def killed(*_):
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(workspace, "_join", killed)
        with pytest.raises(asyncio.CancelledError):
            a.prepare()
    host.git("branch", "-D", BRANCH, cwd=host.root / f"bare/{SHOP}.git")
    a.prepare()
    (a.repo / "more.txt").write_text("M\n")
    a.finish()
    a.prepare()
    assert (a.repo / "more.txt").exists()


def test_a_deleted_branch_is_pushed_again(host, a):
    host.git("branch", "-D", BRANCH, cwd=host.root / f"bare/{SHOP}.git")
    assert a.prepare()["conflicts"] == []
    (a.repo / "more.txt").write_text("M\n")
    assert a.finish()["pushed"]
    assert host.show(SHOP, BRANCH).split() == ["a.txt", "app.py", "more.txt", "same.txt"]


# ---- the tasks that build on it ----
def test_the_next_task_gets_the_reviewers_commit(tmp_path, host, gh, a):
    host.review(SHOP, BRANCH, {"review.txt": "R\n", "same.txt": "reviewed\n"})
    b = Job(tmp_path, "b", before=(a,), gh=gh)
    assert b.prepare()["conflicts"] == [] and (b.repo / "same.txt").read_text() == "reviewed\n"
    (b.repo / "b.txt").write_text("B\n")
    b.finish()
    assert host.show(SHOP, "agent/coder/b").split() == ["a.txt", "app.py", "b.txt", "review.txt", "same.txt"]
    assert "b.txt" in b.out["stat"] and "review.txt" not in b.out["stat"]


def test_the_next_task_uses_the_folder_when_the_branch_is_deleted(tmp_path, host, gh, a):
    host.git("branch", "-D", BRANCH, cwd=host.root / f"bare/{SHOP}.git")
    assert "a.txt" in Job(tmp_path, "b", before=(a,), gh=gh).do({"b.txt": "B\n"}).files()


def test_the_next_task_gets_both_when_the_branch_was_rewritten(tmp_path, host, gh, a):
    bare = host.root / f"bare/{SHOP}.git"
    host.git("update-ref", f"refs/heads/{BRANCH}", "main", cwd=bare)
    host.review(SHOP, BRANCH, {"review.txt": "R\n", "same.txt": "reviewed\n"})
    b = Job(tmp_path, "b", before=(a,), gh=gh)
    assert b.prepare()["conflicts"] == ["same.txt"]
    assert {"a.txt", "review.txt"} <= set(b.files())


# ---- the changed files ----
def test_commits_of_main_are_not_the_tasks_changes(tmp_path, host, gh, a):
    host.review(SHOP, "main", {"newmain.txt": "N\n", "app.py": "2\n"})
    host.review(SHOP, BRANCH, {}, update=True)
    a.prepare()
    (a.repo / "more.txt").write_text("M\n")
    stat = a.finish()["stat"]
    assert (a.repo / "newmain.txt").exists() and "newmain.txt" not in stat and "app.py" not in stat
    assert "a.txt" in stat and "more.txt" in stat

    shutil.rmtree(a.dir)  # cleaned up, and main went on
    host.review(SHOP, "main", {"later.txt": "L\n"})
    a.prepare()
    (a.repo / "last.txt").write_text("L\n")
    stat = a.finish()["stat"]
    assert not any(n in stat for n in ("newmain.txt", "app.py", "later.txt")), stat
    assert all(n in stat for n in ("a.txt", "more.txt", "last.txt"))


# ---- another address ----
def test_a_task_does_not_go_on_in_another_repository(host, a):
    old, new = a.gh, repo_of(host.repo("acme/other", START, TOKEN), TOKEN)
    a.gh = new
    with pytest.raises(RepoError, match=r"acme/shop.git' to '.*acme/other.git': create a new task group"):
        a.prepare()
    assert host.branches("acme/other") == ["main"]
    a.gh = old | {"token": None}  # another token, or none, is no other repository
    assert a.prepare()["reused"]


# ---- what the repository's .gitattributes asks for ----
@pytest.mark.parametrize("rule", ["* text eol=lf", "*.txt text", "*.txt text eol=crlf", "* text=auto"])
def test_line_endings_are_nobodys_change(host, tmp_path, rule):
    """A file that was committed with CRLF although the rule says text: git calls it changed after each checkout."""
    files = {".gitattributes": f"{rule}\n", "w.txt": "one\r\ntwo\r\n"}
    gh = repo_of(host.repo("acme/win", files, TOKEN), TOKEN)
    idle = Job(tmp_path, "idle", gh=gh)
    idle.prepare()
    assert not idle.finish()["changed"]
    first = Job(tmp_path, "first", gh=gh).do({"a.txt": "A\n"})
    second = Job(tmp_path, "second", gh=gh, before=[first])
    assert second.prepare()["conflicts"] == [] and (second.repo / "a.txt").read_text() == "A\n"


def test_long_conflict_markers_are_seen_too(host, tmp_path):
    files = {".gitattributes": "*.txt conflict-marker-size=32\n", "g.txt": "start\n"}
    gh = repo_of(host.repo("acme/docs", files, TOKEN), TOKEN)
    both = [Job(tmp_path, k, gh=gh).do({"g.txt": f"{k}\n"}) for k in ("one", "two")]
    c = Job(tmp_path, "both", gh=gh, before=both)
    assert c.prepare()["conflicts"] == ["g.txt"]
    (c.repo / "o.txt").write_text("other\n")
    with pytest.raises(RepoError, match=r"g\.txt"):
        c.finish()
