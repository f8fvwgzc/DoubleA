"""Who Codex is in the Docker sandbox (app/runners/sandbox.py): on Linux a mounted folder keeps its owner."""

import asyncio
import os

import pytest
from app.config import settings
from app.runners import sandbox


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "codex_cmd", None)
    monkeypatch.setattr(sandbox, "LINUX", True)
    for name in ("repo/.git", "repo/src", ".codex", ".marketplaces/lint"):
        (tmp_path / name).mkdir(parents=True)
    return sandbox.Docker("r1", tmp_path, {})


def start(box, monkeypatch, uid: int, gid: int) -> tuple[str, list]:
    """The command as this user starts it, and what was given to another owner."""
    given = []
    monkeypatch.setattr(os, "getuid", lambda: uid)
    monkeypatch.setattr(os, "getgid", lambda: gid)
    monkeypatch.setattr(os, "chown", lambda what, *who, **how: given.append((what, who, how)))
    return " ".join(asyncio.run(box.open())), given


def test_another_user_of_linux_can_write_its_folder_and_home(box, monkeypatch):
    argv, given = start(box, monkeypatch, 1001, 1002)
    assert "--user 1001:1002" in argv and "/home/agent:uid=1001,gid=1002," in argv
    assert "-e HOME=/home/agent" in argv, "Docker says / for an id that the image does not know"
    assert argv.index("--user") < argv.index(settings().sandbox_image) and not given


@pytest.mark.parametrize(("linux", "uid"), [(True, 1000), (False, 501), (False, 0)])
def test_the_images_user_stays_where_it_fits(box, monkeypatch, linux, uid):
    monkeypatch.setattr(sandbox, "LINUX", linux)
    argv, given = start(box, monkeypatch, uid, 20)
    assert "--user" not in argv and "HOME=/home" not in argv and "/home/agent:uid=1000,gid=1000," in argv
    assert not given


def test_root_gives_the_folder_away_and_never_runs_the_sandbox(box, monkeypatch, tmp_path):
    (tmp_path / "checkout.json").write_text("{}")
    (tmp_path / "repo/src/a.py").write_text("")
    (tmp_path / "repo/passwd").symlink_to("/etc/passwd")
    (tmp_path / "repo/etc").symlink_to("/etc")
    argv, given = start(box, monkeypatch, 0, 0)
    assert "--user" not in argv and "/home/agent:uid=1000,gid=1000," in argv
    names = [what for what, _, _ in given if isinstance(what, str)]
    assert sorted(names) == ["a.py", "passwd"], "what oce-svc keeps beside the checkout stays its own"
    assert len(given) - len(names) == 6, "repo, .git, src, .codex, .marketplaces, lint; not /etc"
    assert all(who == (1000, 1000) for _, who, _ in given)
    assert all(how["follow_symlinks"] is False and "dir_fd" in how for what, _, how in given if what in names)
