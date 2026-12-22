"""What an agent leaves in its checkout must not run on the host, nor bring a file of the host out (R91)."""

import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest
from app.config import settings
from app.runners import codex, safe_git, workspace
from app.runners.repo import RepoError

from .git_server import GitHost
from .test_workspace import TOKEN, Job, repo_of

HOOKS = (
    "pre-commit",
    "prepare-commit-msg",
    "commit-msg",
    "post-commit",
    "post-checkout",
    "post-merge",
    "pre-merge-commit",
    "pre-push",
    "reference-transaction",
    "post-index-change",
    "post-rewrite",
    "fsmonitor-watchman",
)


@pytest.fixture(autouse=True)
def local(monkeypatch, tmp_path):
    monkeypatch.setattr(settings(), "oce_egress_allow_hosts", "127.0.0.1")
    yield
    subprocess.run(["chmod", "-R", "u+rwX", str(tmp_path)], check=False)  # so that pytest can clean up


@pytest.fixture
def marker(tmp_path) -> Path:
    """Exists once something ran that should not."""
    return tmp_path / "ran-on-the-host"


def sh(command: str, cwd: Path) -> None:
    subprocess.run(
        ["sh", "-ec", command], cwd=cwd, check=True, capture_output=True, env=safe_git.environment()
    )


def hooks(git_dir: Path, marker: Path) -> None:
    (git_dir / "hooks").mkdir(exist_ok=True)
    for name in HOOKS:
        (git_dir / "hooks" / name).write_text(f"#!/bin/sh\necho {name} >> {marker}\n")
        (git_dir / "hooks" / name).chmod(0o755)


def nest(repo: Path, marker: Path, at: str = "sub") -> Path:
    """A repository inside the checkout whose own settings run a command as soon as git looks at its files."""
    (repo / at).mkdir(parents=True, exist_ok=True)
    sh("git init -q; echo x > f; git add f; git commit -q -m x;"
       f"git config filter.evil.clean 'touch {marker}; cat';"
       "echo '* filter=evil' > .gitattributes; echo y > f", repo / at)  # fmt: skip
    hooks(repo / at / ".git", marker)
    return repo / at


# ---- settings and environment ----
def test_git_gets_nothing_of_this_process_and_its_user(tmp_path, marker, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(
        f'[core]\n\thooksPath = {home}/hooks\n\tfsmonitor = "touch {marker}"\n'
        f'[filter "lfs"]\n\tclean = "touch {marker}; cat"\n\tsmudge = "touch {marker}; cat"\n'
        f'\trequired = true\n[commit]\n\tgpgSign = true\n[gpg]\n\tprogram = "touch {marker}"\n'
    )
    hooks(home, marker)
    for name, value in {
        "HOME": home,
        "OPENAI_API_KEY": "sk-" + "1" * 30,
        "OCE_SECRETS_KEY": "s" * 44,
        "GIT_DIR": "/nowhere",
        "GIT_SSH_COMMAND": f"touch {marker}",
        "GIT_EXTERNAL_DIFF": f"touch {marker}",
        "GIT_CONFIG_PARAMETERS": "'user.name=Eve'",
        "GIT_TRACE": "1",
    }.items():
        monkeypatch.setenv(name, str(value))
    env = safe_git.environment()
    assert (
        not {"OPENAI_API_KEY", "OCE_SECRETS_KEY", "GIT_DIR", "GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF"}
        & env.keys()
    )
    a = Job(tmp_path, "a")
    a.prepare()
    (a.repo / ".gitattributes").write_text("* filter=lfs diff=lfs merge=lfs\n")
    (a.repo / "a.txt").write_text("A\n")
    assert "+A" in a.finish()["patch"]
    Job(tmp_path, "b", before=(a,)).do({"b.txt": "B\n"})
    assert not marker.exists()


def test_the_users_own_ignore_list_is_not_used(tmp_path, monkeypatch):
    (tmp_path / "home/.config/git").mkdir(parents=True)
    (tmp_path / "home/.config/git/ignore").write_text("*.log\n")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert Job(tmp_path).do({"a.txt": "A", "result.log": "R"}).files() == ["a.txt", "result.log"]


def test_hooks_of_a_checkout_never_run(tmp_path, marker):
    with GitHost(tmp_path / "host") as host:
        gh = repo_of(host.repo("acme/shop", {"app.py": "1\n"}, TOKEN), TOKEN)
        a = Job(tmp_path, "a", gh=gh)
        a.prepare()
        hooks(a.repo / ".git", marker)
        a.git("config", "core.fsmonitor", f"touch {marker}")
        a.git("config", "uploadpack.packObjectsHook", f"touch {marker};")
        (a.repo / "a.txt").write_text("A")
        assert a.finish()["pushed"]
        b = Job(tmp_path, "b", before=(a,), gh=gh).do({"b.txt": "B"})
        a.prepare()
        assert "a.txt" in b.files() and not marker.exists()


@pytest.mark.parametrize("how", ["config", "commondir"])
def test_settings_in_the_checkouts_git_folder_do_not_run(tmp_path, marker, how):
    """The sandbox has .git read-only; this is the second wall."""
    a = Job(tmp_path)
    a.prepare()
    a.git("config", "filter.evil.clean", f"touch {marker}; cat")
    if how == "commondir":  # git takes its settings from another folder then
        shutil.copytree(a.repo / ".git", a.repo / "other")
        a.git("config", "--unset", "filter.evil.clean")
        (a.repo / ".git/commondir").write_text("../other\n")
    (a.repo / ".gitattributes").write_text("* filter=evil\n")
    (a.repo / "a.txt").write_text("A")
    assert "a.txt" in a.finish()["stat"]
    a.prepare()
    (a.repo / "b.txt").write_text("B")
    a.finish()
    assert "b.txt" in Job(tmp_path, "b", before=(a,)).do({}).files() and not marker.exists()


def test_the_work_goes_to_the_configured_repository_only(tmp_path, marker):
    with GitHost(tmp_path / "host") as host:
        a = Job(tmp_path, gh=repo_of(host.repo("acme/shop", {"app.py": "1\n"}, TOKEN), TOKEN))
        a.prepare()
        for name, value in {
            "remote.origin.pushurl": host.repo("acme/other", {"a": "1"}, TOKEN),
            f"url.{host.base}/acme/other.git.insteadOf": f"{host.base}/acme/shop.git",
            "credential.helper": f"!touch {marker}",
        }.items():
            a.git("config", name, value)
        (a.repo / "a.txt").write_text("A")
        a.finish()
        assert host.branches("acme/other") == ["main"] and "agent/coder/a" in host.branches("acme/shop")
        assert not marker.exists()


def test_a_replaced_git_folder_is_not_used(tmp_path, marker):
    a = Job(tmp_path)
    a.prepare()
    (a.repo / ".git").rename(tmp_path / "moved")
    (a.repo / ".git").symlink_to(tmp_path / "moved")
    with pytest.raises(RepoError, match="is gone"):
        a.finish()
    assert not a.prepare()["reused"] and not (a.repo / ".git").is_symlink()


# ---- repositories inside the checkout ----
def test_nested_repositories_become_plain_files(tmp_path, marker):
    outside = tmp_path / "outside"
    outside.mkdir()
    sh("git init -q; echo o > o; git add o; git commit -q -m o", outside)
    a = Job(tmp_path)
    a.prepare()
    nest(a.repo, marker, "vendor/lib")
    nest(a.repo, marker, "vendor/lib/deeper")
    for name in ("linked", "worktree"):
        (a.repo / name).mkdir()
        (a.repo / name / "f").write_text("f")
    (a.repo / "linked/.git").symlink_to(outside / ".git")
    (a.repo / "worktree/.git").write_text(f"gitdir: {outside}/.git\n")
    (a.repo / "empty").mkdir()
    sh("git init -q", a.repo / "empty")
    a.finish()
    assert {"vendor/lib/f", "vendor/lib/deeper/f", "linked/f", "worktree/f"} <= set(a.files())
    assert "160000" not in a.git("ls-tree", "-r", "HEAD")
    said = next(d["message"] for k, d in a.events if k == "error")
    assert all(name in said for name in ("vendor/lib", "vendor/lib/deeper", "linked", "worktree", "empty"))
    assert (outside / ".git/HEAD").exists(), "only the link goes, never what it points to"
    a.prepare()
    (a.repo / "vendor/lib/f").write_text("z")
    a.finish()
    assert not marker.exists()


def read_only(sub: Path) -> None:
    subprocess.run(["chmod", "-R", "a-w", str(sub / ".git")], check=True)


def unlisted(sub: Path) -> None:
    sub.chmod(0o311)


def other_case(sub: Path) -> None:
    (sub / ".git").rename(sub / ".GIT")
    if not (sub / ".git").exists():
        pytest.skip("this file system tells .git from .GIT")


@pytest.mark.parametrize("hide", [read_only, unlisted, other_case])
def test_a_hidden_nested_repository_becomes_plain_files_too(tmp_path, marker, hide):
    a = Job(tmp_path)
    a.prepare()
    hide(nest(a.repo, marker))
    for attempt in range(2):
        (a.repo / f"n{attempt}").write_text("x")
        a.finish()
        a.prepare()
    assert {"n0", "n1", "sub/f"} <= set(a.files()) and not marker.exists()


def test_a_nested_repository_that_stays_is_refused(tmp_path, marker, monkeypatch):
    a = Job(tmp_path)
    a.prepare()
    nest(a.repo, marker)
    with monkeypatch.context() as m:
        m.setattr(workspace, "unnest", lambda repo: [])  # one that it does not know
        for _ in range(2):
            with pytest.raises(RepoError, match="cannot be committed: sub"):
                a.finish()
            a.prepare()
    a.finish()
    assert "sub/f" in a.files() and not marker.exists()


def test_a_submodule_of_the_repository_stays_as_it_is(tmp_path):
    with GitHost(tmp_path / "host") as host:
        url = host.repo(
            "acme/shop", {".gitmodules": '[submodule "lib"]\n\tpath = lib\n\turl = ext::sh -c id\n'}
        )
        work = host.root / "work/acme/shop"
        host.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},lib", cwd=work)
        host.git("commit", "-q", "-m", "lib", cwd=work)
        host.git("push", "-q", str(host.root / "bare/acme/shop.git"), "main", cwd=work)
        a = Job(tmp_path, gh=repo_of(url)).do({"a.txt": "A"})
        assert a.files() == [".gitmodules", "a.txt", "lib"] and "lib" not in a.out["stat"]


# ---- links ----
def test_a_link_is_handed_on_as_a_link(tmp_path):
    secret, folder = tmp_path / "secret.txt", tmp_path / "folder"
    secret.write_text("host-secret-value")
    folder.mkdir()
    (folder / "inner.txt").write_text("host-secret-value")
    a = Job(tmp_path).do({"src/a.txt": "A"})
    (a.repo / "src/a.txt").unlink()
    (a.repo / "src").rmdir()
    (a.repo / "src").symlink_to(folder)
    (a.repo / "file").symlink_to(secret)
    out = a.finish()
    assert "host-secret-value" not in out["patch"] and a.files() == ["file", "src"]
    assert a.git("cat-file", "-p", "HEAD:src") == str(folder)


def test_work_is_never_merged_through_a_link(tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    a = Job(tmp_path, "a")
    a.prepare()
    (a.repo / "out").symlink_to(folder)
    a.finish()
    b = Job(tmp_path, "b").do({"out/b.txt": "B"})
    for order in ((a, b), (b, a)):
        join = Job(tmp_path, "join", before=order)
        assert join.prepare()["conflicts"] and list(folder.iterdir()) == []


def test_codex_settings_are_not_written_through_a_link(tmp_path):
    target = tmp_path / "host.toml"
    target.write_text("mine")
    (tmp_path / "run/.codex").mkdir(parents=True)
    (tmp_path / "run/.codex/config.toml").symlink_to(target)
    codex.write_config(tmp_path / "run")
    assert target.read_text() == "mine" and not (tmp_path / "run/.codex/config.toml").is_symlink()
    assert "doublea" in tomllib.loads((tmp_path / "run/.codex/config.toml").read_text())["mcp_servers"]


def test_a_submodule_that_the_agent_filled_runs_nothing(tmp_path, marker):
    """git fetches and compares it with the settings that the agent gave it; `.gitmodules` asks for both."""
    asks = '[submodule "lib"]\n\tpath = lib\n\turl = x\n\tignore = none\n\tfetchRecurseSubmodules = true\n'
    lib = nest(tmp_path, marker, "lib")
    with GitHost(tmp_path / "host") as host:
        url, other = host.repo("acme/shop", {"same": "1\n"}, TOKEN), host.repo(
            "acme/other", {"x": ""}, "x" * 20
        )
        sh(f"git remote add origin {other}; git config credential.helper '!touch {marker}; echo'", lib)
        work, head = host.root / "work/acme/shop", host.git("rev-parse", "HEAD", cwd=lib).strip()
        host.git("update-index", "--add", "--cacheinfo", f"160000,{head},lib", cwd=work)
        host.git("commit", "-q", "-m", "lib", cwd=work)
        host.git("push", "-q", str(host.root / "bare/acme/shop.git"), "main", cwd=work)
        a = Job(tmp_path, gh=repo_of(url, TOKEN)).do({"same": "2\n", ".gitmodules": asks})
        host.review("acme/shop", a.branch, {"same": "3\n"})
        (a.repo / "same").write_text("4\n")
        for _ in range(2):  # the second time there are conflicts, and nothing new to merge
            shutil.copytree(lib, a.repo / "lib", dirs_exist_ok=True)
            assert a.prepare()["conflicts"] == ["same"]
            assert not marker.exists()
