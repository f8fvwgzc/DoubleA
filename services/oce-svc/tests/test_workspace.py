"""The checkout of a code task (R91, app/runners/workspace.py) with real git: its start and its results."""

import asyncio
import os
import shutil
import stat
import subprocess
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.config import settings
from app.runners import safe_git, workspace
from app.runners.repo import RepoError
from app.utils.egress import EgressError
from app.utils.redact import Redactor

from .git_server import GitHost, basic

TOKEN = "repo-token-" + "7" * 24


class Job:
    """One task: its folder, and what the runner does with it (prepare, the agent's work, finish)."""

    def __init__(
        self,
        root: Path,
        key: str = "a",
        before: tuple[Job, ...] = (),
        gh: dict | None = None,
        agent: str = "Coder",
    ):
        self.key, self.gh, self.id = key, gh, str(uuid.uuid4())
        self.dir, self.branch = root / self.id, f"agent/coder/{key}"
        self.repo, self.events, self.info = self.dir / "repo", [], {}
        self.out: dict = {}
        self.ctx = SimpleNamespace(
            trigger={"before": [b.handed_on() for b in before]},
            redactor=Redactor([TOKEN]),
            emit=self.emit,
            agent={"name": agent},
            harness={"sandbox": "workspace-write"},
        )

    async def emit(self, kind: str, data: dict) -> None:
        self.events.append((kind, data))

    def handed_on(self) -> dict:
        return {
            "key": self.key,
            "task_id": self.id,
            "branch": self.out.get("branch"),
            "pushed": self.out.get("pushed"),
        }

    def prepare(self) -> dict:
        self.info = asyncio.run(workspace.prepare(self.ctx, self.dir, self.gh, self.branch))
        return self.info

    def finish(self, title: str = "Work") -> dict:
        self.out = asyncio.run(workspace.finish(self.ctx, self.dir, self.gh, self.info, title, "What I did"))
        return self.out

    def do(self, files: dict[str, str], title: str = "Work") -> Job:
        """The whole task: the agent writes `files`."""
        self.prepare()
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        self.finish(title)
        return self

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, capture_output=True, text=True, check=True
        ).stdout

    def files(self) -> list[str]:
        return self.git("ls-tree", "-r", "--name-only", "HEAD").split()


@pytest.fixture(autouse=True)
def local(monkeypatch):
    monkeypatch.setattr(settings(), "oce_egress_allow_hosts", "127.0.0.1")


@pytest.fixture
def host(tmp_path):
    with GitHost(tmp_path / "host") as h:
        yield h


def repo_of(url: str, token: str | None = None) -> dict:
    return {"url": url, "token": token, "default_branch": "main", "pull_requests": False, "repo": "acme/shop"}


def apply(patch: str, onto: Path, git) -> None:
    git("am", "-q", cwd=onto, stdin=patch.encode())


# ---- what a task starts from ----
def test_a_task_without_a_repository_gives_a_patch_of_its_own_work(tmp_path, host):
    a = Job(tmp_path)
    info = a.prepare()
    assert info["branch"] == "agent/coder/a" and not info["reused"] and info["conflicts"] == []
    (a.repo / "run.sh").write_text("#!/bin/sh\n")
    (a.repo / "run.sh").chmod(0o755)
    (a.repo / "logo.bin").write_bytes(bytes(range(256)))
    (a.repo / "ünïcode name.txt").write_text("grüße\n")
    out = a.finish("Add three files")
    assert (out["changed"], out["pushed"]) == (True, False) and "run.sh" in out["stat"]
    assert a.git("log", "-1", "--format=%an|%s").strip() == "Coder|Add three files"
    host.repo("acme/empty", {"README.md": "x"})
    onto = host.root / "work/acme/empty"
    apply(out["patch"], onto, host.git)
    assert (onto / "logo.bin").read_bytes() == bytes(range(256))
    assert (onto / "ünïcode name.txt").read_text() == "grüße\n"
    assert os.stat(onto / "run.sh").st_mode & stat.S_IXUSR


def test_nothing_changed(tmp_path):
    a = Job(tmp_path).do({})
    assert a.out == {"changed": False, "pushed": False}


def test_ignored_files_stay_out(tmp_path):
    a = Job(tmp_path).do({".gitignore": "node_modules/\n", "node_modules/x.js": "1", "a.js": "2"})
    assert a.files() == [".gitignore", "a.js"]


def test_the_work_of_the_tasks_before_is_merged_in(tmp_path):
    a = Job(tmp_path, "a").do({"a.txt": "A\n"})
    b = Job(tmp_path, "b", before=(a,)).do({"b.txt": "B\n"})
    c = Job(tmp_path, "c", before=(a,)).do({"c.txt": "C\n"})
    join = Job(tmp_path, "join", before=(b, c)).do({"join.txt": "J\n"})
    assert join.files() == ["a.txt", "b.txt", "c.txt", "join.txt"] and join.info["conflicts"] == []
    assert (
        "join.txt" in join.out["patch"] and "b.txt" not in join.out["patch"]
    ), "only its own work is in its patch"
    quiet = Job(tmp_path, "quiet", before=(b, c)).do({})
    assert quiet.out["changed"] is False, "the work of others is not its change"


def test_a_conflict_is_committed_with_its_markers_and_reported(tmp_path):
    base = Job(tmp_path, "base").do({"same.txt": "start\n", "gone.txt": "start\n", "quiet.txt": "q\n"})
    left = Job(tmp_path, "left", before=(base,)).do({"same.txt": "left\n", "gone.txt": "left\n"})
    right = Job(tmp_path, "right", before=(base,))
    right.prepare()
    (right.repo / "same.txt").write_text("right\n")
    (right.repo / "gone.txt").unlink()
    right.finish()
    join = Job(tmp_path, "join", before=(left, right))
    info = join.prepare()
    assert info["conflicts"] == ["gone.txt", "same.txt"]
    text = (join.repo / "same.txt").read_text()
    assert "<<<<<<<" in text and "left" in text and "right" in text
    assert join.git("status", "--porcelain") == "", "nothing is left half merged"
    note = workspace.conflict_note(info["conflicts"])
    assert "- gone.txt" in note and "- same.txt" in note and "quiet.txt" not in note
    (join.repo / "same.txt").write_text("left and right\n")
    out = join.finish()
    assert out["changed"] and "left and right" in out["patch"] and "gone.txt" not in out["stat"]
    assert workspace.conflict_note([]) == ""


def test_the_next_attempt_still_hears_about_unsolved_conflicts(tmp_path):
    names = ("partly", "solved", "untouched")
    base = Job(tmp_path, "base").do({"gone": "start\n"})
    left = Job(tmp_path, "left", before=(base,)).do({n: "left\n" for n in names} | {"gone": "left\n"})
    right = Job(tmp_path, "right", before=(base,))
    right.prepare()
    (right.repo / "gone").unlink()
    for n in names:
        (right.repo / n).write_text("right\n")
    right.finish()
    join = Job(tmp_path, "join", before=(left, right))
    assert join.prepare()["conflicts"] == ["gone", *names]
    assert join.prepare()["conflicts"] == ["gone", *names], "the agent never started"
    (join.repo / "solved").write_text("left and right\n")
    (join.repo / "partly").write_text("more\n" + (join.repo / "partly").read_text())
    assert join.prepare()["conflicts"] == ["gone", "partly", "untouched"], "`gone` has no markers to look for"
    with pytest.raises(RepoError, match="conflict markers: partly, untouched"):
        join.finish()
    assert join.prepare()["conflicts"] == ["partly", "untouched"], "the attempt decided about `gone`"
    for n in ("partly", "untouched"):
        (join.repo / n).write_text("left and right\n")
    out = join.finish()
    assert out["changed"] and "conflicts" not in out and "<<<<<<<" not in join.git("show", "HEAD:partly")
    assert join.prepare()["conflicts"] == []


@pytest.mark.parametrize("solved", [True, False])
def test_a_text_about_git_may_hold_markers(tmp_path, solved):
    example = "\n" * 9 + "An example:\n<<<<<<< HEAD\none\n=======\ntwo\n>>>>>>> main\n"
    base = Job(tmp_path, "base").do({"howto.md": "title\n" + example, "other.md": "title\n"})
    sides = tuple(
        Job(tmp_path, n, before=(base,)).do({"howto.md": f"{n}\n" + example, "other.md": f"{n}\n"})
        for n in ("left", "right", "third")
    )
    join = Job(tmp_path, "join", before=sides)
    assert join.prepare()["conflicts"] == ["howto.md", "other.md"]
    (join.repo / "other.md").write_text("all\n")
    if solved:
        (join.repo / "howto.md").write_text("all\n" + example)
        assert join.finish()["changed"] and join.prepare()["conflicts"] == []
        return
    text = (join.repo / "howto.md").read_text()
    for left in (text.replace(">>>>>>> refs/doublea/", "solved "), text.replace("<<<<<<< HEAD", "", 1)):
        (join.repo / "howto.md").write_text(left)  # half of the markers is left
        assert join.prepare()["conflicts"] == ["howto.md"]
    with pytest.raises(RepoError, match="conflict markers: howto.md"):
        join.finish()


def test_a_task_that_may_not_write_tells_which_conflicts_it_saw(tmp_path):
    base = Job(tmp_path, "base").do({"same.txt": "start\n"})
    sides = tuple(Job(tmp_path, n, before=(base,)).do({"same.txt": f"{n}\n"}) for n in ("left", "right"))
    look = Job(tmp_path, "look", before=sides)
    look.ctx.harness = {"sandbox": "read-only"}
    look.prepare()
    assert look.finish() == {"changed": False, "pushed": False, "conflicts": ["same.txt"]}


def test_a_task_goes_on_in_its_folder(tmp_path):
    a = Job(tmp_path).do({"one.txt": "1"})
    again = a.prepare()
    assert again["reused"] and again["branch"] == "agent/coder/a" and (a.repo / "one.txt").exists()
    (a.repo / "two.txt").write_text("2")
    out = a.finish()
    assert out["patch"].count("\nSubject: ") == 2 and "one.txt" in out["stat"], "the patch holds all attempts"
    shutil.rmtree(a.repo / ".git")  # a start that was cut off: no finished checkout
    assert not a.prepare()["reused"] and not (a.repo / "one.txt").exists()


def test_work_before_that_is_gone_is_named(tmp_path):
    a = Job(tmp_path, "build-api").do({"a.txt": "A"})
    shutil.rmtree(a.dir)
    with pytest.raises(RepoError, match="'build-api' is gone: create a new task group"):
        Job(tmp_path, "b", before=(a,)).prepare()


# ---- results ----
def test_a_patch_over_the_limit_is_left_out_with_a_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "MAX_PATCH", 2000)
    big = Job(tmp_path, "big").do({"big.txt": "line\n" * 1000})
    assert big.out["changed"] and "patch" not in big.out and "more than 2000" in big.out["patch_error"]
    assert "patch" in Job(tmp_path, "small").do({"small.txt": "x\n"}).out


def test_a_patch_keeps_files_in_another_encoding(tmp_path, host):
    files = {
        "menu.txt": "café\n".encode("latin-1"),
        "late-nul.txt": b"x" * 9000 + b"\0\n",  # git looks for a NUL in the first 8000 bytes only
        "plain.txt": b"plain\n",
        ".gitattributes": b"menu.txt diff=python\nplain.txt diff\n",  # its author wants to see them as text
    }
    a = Job(tmp_path)
    a.prepare()
    for name, data in files.items():
        (a.repo / name).write_bytes(data)
    out = a.finish()
    assert out["patch"].isascii() and "\0" not in out["patch"]
    host.repo("acme/empty", {"README.md": "x"})
    onto = host.root / "work/acme/empty"
    apply(out["patch"], onto, host.git)
    assert {n: (onto / n).read_bytes() for n in files} == files


def test_a_very_large_file_is_never_read_into_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "BIG_FILE", 100_000)
    a = Job(tmp_path).do({"dump.sql": "line\n" * 50_000})  # its patch would be small: it compresses well
    assert "dump.sql" in a.out["stat"] and "more than 100000 bytes" in a.out["patch_error"]
    with pytest.raises(RepoError, match="git gave more than 1000 bytes"):
        asyncio.run(safe_git.git("cat-file", "-p", "HEAD:dump.sql", cwd=a.repo, most=1000))


# ---- a git that was killed ----
def test_locks_of_a_killed_git_do_not_stop_the_next_attempt(tmp_path):
    a = Job(tmp_path).do({"one.txt": "1"})
    for name in ("index.lock", "HEAD.lock", "refs/heads/agent/coder/a.lock"):
        (a.repo / ".git" / name).touch()
    assert a.prepare()["reused"]
    (a.repo / ".git/index.lock").touch()  # also one that is left when the agent has done its work
    (a.repo / "two.txt").write_text("2")
    a.finish()
    assert a.files() == ["one.txt", "two.txt"]


def test_git_can_clean_up_before_it_is_killed(tmp_path, monkeypatch):
    said, ready = tmp_path / "said", tmp_path / "ready"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/git").write_text(
        f"#!/bin/sh\ntrap 'echo bye > {said}; exit 1' TERM\ntouch {ready}\nsleep 30 & wait\n"
    )
    (tmp_path / "bin/git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")

    async def stopped():
        t = asyncio.create_task(safe_git.git("add", "-A", cwd=tmp_path))
        async with asyncio.timeout(20):
            while not ready.exists():  # noqa: ASYNC110
                await asyncio.sleep(0.02)
        t.cancel()
        await t

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stopped())
    assert said.read_text() == "bye\n"


@pytest.mark.parametrize(
    ("title", "agent"),
    [
        pytest.param("- # $(id) `id`\nsecond line", 'Ann <ann@x> "quoted"', id="odd"),
        pytest.param("  ", "Coder", id="blank-title"),
        pytest.param("Work", "<>", id="odd-agent"),
    ],
)
def test_any_title_and_agent_name_can_be_committed(tmp_path, title, agent):
    a = Job(tmp_path, agent=agent).do({"a.txt": "A"}, title)
    assert a.out["changed"] and a.files() == ["a.txt"]


# ---- a repository with and without a token ----
def test_the_branch_is_pushed_and_main_stays(tmp_path, host):
    gh = repo_of(host.repo("acme/shop", {"app.py": "print(1)\n"}, TOKEN), TOKEN)
    a = Job(tmp_path, "a", gh=gh).do({"a.txt": "A\n"})
    assert a.out["pushed"] and "patch" not in a.out
    assert host.branches("acme/shop") == ["agent/coder/a", "main"]
    assert host.show("acme/shop", "agent/coder/a").split() == ["a.txt", "app.py"]
    assert host.show("acme/shop", "main").split() == ["app.py"]
    b = Job(tmp_path, "b", before=(a,), gh=gh).do({"b.txt": "B\n"})
    assert host.show("acme/shop", "agent/coder/b").split() == ["a.txt", "app.py", "b.txt"]
    a.prepare()
    (a.repo / "more.txt").write_text("M")
    a.finish()
    assert "more.txt" in host.show("acme/shop", "agent/coder/a"), "the next attempt pushes on the same branch"
    assert all(
        TOKEN not in p.read_text(errors="replace") for j in (a, b) for p in j.dir.rglob("*") if p.is_file()
    )
    assert {auth for _, _, auth in host.requests if auth} == {
        f"AUTHORIZATION: {basic(TOKEN)}".partition(": ")[2]
    }


def test_pushed_work_outlives_its_folder(tmp_path, host):
    gh = repo_of(host.repo("acme/shop", {"app.py": "1\n"}, TOKEN), TOKEN)
    a = Job(tmp_path, "a", gh=gh).do({"a.txt": "A\n"})
    shutil.rmtree(a.dir)
    b = Job(tmp_path, "b", before=(a,), gh=gh).do({"b.txt": "B\n"})
    assert b.files() == ["a.txt", "app.py", "b.txt"]
    a.prepare()
    assert (a.repo / "a.txt").exists(), "the task itself goes on from its branch"
    (a.repo / "a2.txt").write_text("2")
    a.finish()
    assert host.show("acme/shop", "agent/coder/a").split() == ["a.txt", "a2.txt", "app.py"]
    assert "a.txt" in a.out["stat"] and "app.py" not in a.out["stat"]


def test_without_a_token_the_repository_is_read_and_a_patch_comes_back(tmp_path, host):
    url = host.repo("acme/open", {"app.py": "print(1)\n"})
    a = Job(tmp_path, gh=repo_of(url)).do({"app.py": "print(2)\n"})
    assert not a.out["pushed"] and host.branches("acme/open") == ["main"]
    onto = host.root / "work/acme/open"
    apply(a.out["patch"], onto, host.git)
    assert (onto / "app.py").read_text() == "print(2)\n"


def test_a_repository_that_cannot_be_read(tmp_path, host, monkeypatch):
    url = host.repo("acme/shop", {"a": "1"}, TOKEN)
    for gh in (repo_of(url), repo_of(url, "wrong-token-123"), repo_of(url.replace("shop", "none"), TOKEN)):
        with pytest.raises(RepoError, match="git fetch failed") as e:
            Job(tmp_path, gh=gh).prepare()
        assert "wrong-token" not in str(e.value) and TOKEN not in str(e.value)
    with pytest.raises(RepoError, match="refs/heads/develop"):
        Job(tmp_path, gh=repo_of(url, TOKEN) | {"default_branch": "develop"}).prepare()
    monkeypatch.setattr(safe_git, "GIT_TIMEOUT_S", 0.5)
    with pytest.raises(RepoError, match="took longer"):
        Job(tmp_path, gh=repo_of(f"{host.base}/slow/acme/shop.git", TOKEN)).prepare()


def test_the_operators_own_login_is_not_used(tmp_path, host, monkeypatch):
    url = host.repo("acme/private", {"a": "1"}, TOKEN)
    (tmp_path / "home").mkdir()
    (tmp_path / "home/.netrc").write_text(f"machine 127.0.0.1 login x-access-token password {TOKEN}\n")
    (tmp_path / "home/.netrc").chmod(0o600)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    with pytest.raises(RepoError, match="git fetch failed"):
        Job(tmp_path, gh=repo_of(url)).prepare()
    assert {auth for _, _, auth in host.requests} == {""}


def test_a_redirect_is_not_followed(tmp_path, host):
    host.repo("acme/shop", {"a": "1"})
    with GitHost(tmp_path / "other") as other:
        other.repo("acme/shop", {"a": "1"})
        host.moved_to = other.base
        with pytest.raises(RepoError):
            Job(tmp_path, gh=repo_of(f"{host.base}/moved/acme/shop.git", TOKEN)).prepare()
        assert other.requests == [] and host.requests


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc",
        "ext::sh -c id",
        "ssh://git@127.0.0.1/a/b",
        "http://10.0.0.1/a/b.git",
        "https://10.0.0.1/a/b.git",
        "http://a:b@127.0.0.1/a/b.git",
    ],
)
def test_addresses_that_git_never_calls(tmp_path, url):
    with pytest.raises(EgressError):
        Job(tmp_path, gh=repo_of(url, TOKEN)).prepare()


def test_only_agent_branches_are_pushed(tmp_path, host):
    gh = repo_of(host.repo("acme/shop", {"a": "1"}, TOKEN), TOKEN)
    for branch in ("main", "release", "agent/base"):
        a = Job(tmp_path, gh=gh | {"default_branch": "main"})
        a.prepare()
        (a.repo / "x").write_text("x")
        a.info |= {"branch": branch, "base": "agent/base" if branch == "agent/base" else "main"}
        with pytest.raises(RepoError, match="refusing to push"):
            a.finish()
    assert host.branches("acme/shop") == ["main"]
