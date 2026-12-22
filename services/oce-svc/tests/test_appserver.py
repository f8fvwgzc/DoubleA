"""Codex app-server client (docs/codex.md) against a fake server speaking the same JSONL protocol."""

import asyncio
import sys
from pathlib import Path

from app.runners.appserver import AppServer, AppServerError
from app.runners.codex import APPROVAL
from app.runners.sandbox import Docker

FAKE = Path(__file__).parent / "fake_appserver.py"


def test_handshake_turn_approval_and_errors():
    async def main():
        notes, asked, completed = [], [], asyncio.Event()

        async def on_notify(method, params):
            notes.append((method, params))
            if method == "turn/completed":
                completed.set()

        async def on_request(method, params):
            asked.append(method)
            return {"decision": "accept"}

        s = AppServer([sys.executable, str(FAKE)], {}, on_notify, on_request)
        await s.start()
        init = await s.request("initialize", {"clientInfo": {"name": "t", "title": "t", "version": "0"}}, 5)
        assert init["userAgent"].startswith("fake")
        await s.notify("initialized")
        th = await s.request("thread/start", {"cwd": "/work/repo"}, 5)
        await s.request(
            "turn/start", {"threadId": th["thread"]["id"], "input": [{"type": "text", "text": "hi"}]}, 5
        )
        await asyncio.wait_for(completed.wait(), 5)
        try:
            await s.request("nope", {}, 5)
            raise AssertionError("expected an error")
        except AppServerError as e:
            assert e.code == -32601
        await s.close(2)
        return notes, asked

    notes, asked = asyncio.run(main())
    methods = [m for m, _ in notes]
    assert methods[:2] == ["turn/started", "item/agentMessage/delta"]
    assert asked == ["item/commandExecution/requestApproval"]
    done = dict(notes)["turn/completed"]
    assert (
        done["turn"]["status"] == "completed" and done["approval"] == "accept"
    ), "our answer reached the server"


def test_exit_fails_pending_requests():
    async def main():
        s = AppServer([sys.executable, "-c", "import sys; sys.stdin.readline()"], {}, _noop, _noop)
        await s.start()
        try:
            await s.request("initialize", {}, 5)
        except AppServerError as e:
            return e.code
        finally:
            await s.close(1)

    assert asyncio.run(main()) == -32000


async def _noop(*_):
    return {}


def test_harness_maps_to_codex():
    assert APPROVAL == {"every-write": "untrusted", "on-request": "on-request", "never": "never"}
    p = Docker("r", Path("/r"), {"sandbox": "workspace-write", "network": "off"}).policy()
    assert p["type"] == "workspaceWrite" and p["networkAccess"] is False
    assert Docker("r", Path("/r"), {"sandbox": "read-only", "network": "off"}).policy()["type"] == "readOnly"


def test_sandbox_command_is_locked_down(tmp_path):
    argv = Docker("r1", tmp_path, {}).argv()
    joined = " ".join(argv)
    assert argv[:3] == ["docker", "run", "-i"] and "--rm" in argv
    assert "--security-opt no-new-privileges" in joined and "--pids-limit" in joined
    assert argv[-2:] == ["codex", "app-server"]
    envs = [argv[i + 1] for i, a in enumerate(argv) if a == "-e"]
    assert all(
        "=" not in e or e.startswith(("CODEX_HOME=", "HOME=")) for e in envs
    ), "secrets pass by name, never by value"
    assert "GITHUB" not in joined, "the GitHub token never enters the sandbox"


def test_sandbox_sees_only_what_codex_needs_and_git_read_only(tmp_path):
    """oce-svc runs git in the checkout afterwards: no command in the container may write its settings (R91)."""

    def mounts() -> dict[str, str]:
        argv = Docker("r1", tmp_path, {}).argv()
        return dict(argv[i + 1].split(":", 1) for i, a in enumerate(argv) if a == "-v")

    own = {
        f"{tmp_path}/repo": "/work/repo",
        f"{tmp_path}/repo/.git": "/work/repo/.git:ro",
        f"{tmp_path}/.codex": "/work/.codex",
    }
    assert mounts() == own
    (tmp_path / ".marketplaces").mkdir()
    assert mounts() == own | {f"{tmp_path}/.marketplaces": "/work/.marketplaces:ro"}


def test_sandbox_lets_codex_sandbox_start_but_nothing_else(tmp_path):
    """R87: Codex's bubblewrap needs user namespaces (Docker's default seccomp blocks them). The profile allows
    those and keeps Docker's blocked list; the container has no capabilities and a read-only image."""
    import json

    from app.config import settings

    argv = Docker("r1", tmp_path, {}).argv()
    joined = " ".join(argv)
    assert "--cap-drop ALL" in joined and "--read-only" in argv
    prof_path = settings().seccomp_path
    assert f"seccomp={prof_path}" in joined and prof_path.is_file()
    prof = json.loads(prof_path.read_text())
    assert prof["defaultAction"] == "SCMP_ACT_ALLOW" and "SCMP_ARCH_AARCH64" in prof["architectures"]
    denied = {n for rule in prof["syscalls"] if rule["action"] == "SCMP_ACT_ERRNO" for n in rule["names"]}
    for name in ("bpf", "keyctl", "kexec_load", "init_module", "open_by_handle_at", "userfaultfd", "clone3"):
        assert name in denied, name
    for name in ("clone", "unshare", "mount", "umount2", "pivot_root", "setns"):
        assert name not in denied, f"bubblewrap needs {name}"
