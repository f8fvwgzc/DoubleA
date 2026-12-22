"""The Kubernetes sandbox (R91, app/runners/sandbox.py): what a run's Pod may have, and its life.

The checks name what must (not) be there, so a new field in the manifest does not break them.
"""

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.config import settings
from app.runners import codex, sandbox
from app.runners.sandbox import SandboxError

from .test_codex_threads import FAKE as FAKE_CODEX
from .test_codex_threads import WS, ctx_for

KEY, OPENAI = "run-key-" + "k" * 32, "sk-" + "a" * 30  # OPENAI: the key in the route of ctx_for
# `kubectl` that logs its call and answers from files: fail.<verb> (stderr, exit 1), out.<verb>, hang.<verb>.
# `exec` runs what follows `--` here, as the Pod would.
KUBECTL = """#!{python}
import json, os, sys, time
from pathlib import Path
at, args = Path({folder!r}), sys.argv[1:]
verb = args[0]
stdin = sys.stdin.read() if verb == "create" else ""
with (at / "calls").open("a") as f:
    f.write(json.dumps([args, stdin]) + "\\n")
if verb == "exec":
    tail = args[args.index("--") + 1:]
    os.execvp(tail[0], tail)
if verb == "wait" and "Failed" in " ".join(args) and not (at / "failed").exists():
    time.sleep(60)
if (at / f"hang.{{verb}}").exists():
    time.sleep(60)
if (at / f"fail.{{verb}}").exists():
    sys.exit((at / f"fail.{{verb}}").read_text())
if (at / f"out.{{verb}}").exists():
    print((at / f"out.{{verb}}").read_text())
"""


class Cluster:
    def __init__(self, folder: Path):
        self.folder = folder

    def set(self, name: str, value: object = "") -> None:
        (self.folder / name).write_text(value if isinstance(value, str) else json.dumps(value))

    def calls(self, verb: str | None = None) -> list[tuple[list[str], str]]:
        log = self.folder / "calls"
        lines = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
        return [(args, stdin) for args, stdin in lines if verb in (None, args[0])]

    def script(self, name: str, text: str) -> None:
        (self.folder / name).write_text(text)
        (self.folder / name).chmod(0o755)


@pytest.fixture
def conf(tmp_path, monkeypatch):
    s = settings()
    for name, value in {
        "sandbox_driver": "kubernetes",
        "sandbox_namespace": "boxes",
        "sandbox_claim": "runs-claim",
        "sandbox_image": "registry.acme.com/sandbox:1",
        "codex_cmd": None,
        "openai_api_key": OPENAI,
        "oce_runs_dir": str(tmp_path / "runs"),
        "oce_mcp_url": "http://oce-svc:8102/mcp",
    }.items():
        monkeypatch.setattr(s, name, value)
    for name in ("POD_NAME", "POD_UID"):
        monkeypatch.delenv(name, raising=False)
    return s


@pytest.fixture
def cluster(tmp_path, monkeypatch, conf):
    c = Cluster(tmp_path / "bin")
    c.folder.mkdir()
    c.script("kubectl", KUBECTL.format(python=sys.executable, folder=str(c.folder)))
    monkeypatch.setenv("PATH", f"{c.folder}:{os.environ['PATH']}")
    return c


def box(key: str = KEY, **harness) -> sandbox.Docker:
    run_dir = settings().runs_dir / "threads/ws/task"
    for name in ("repo/.git", ".codex"):
        (run_dir / name).mkdir(parents=True, exist_ok=True)
    return sandbox.box("r1", run_dir, harness, key)


def pod(**harness) -> tuple[dict, dict, dict]:
    """(the Pod, its container, the container's mounts by path)"""
    m = box(**harness).manifest()
    assert (m["kind"], len(m["spec"]["containers"])) == ("Pod", 1)
    c = m["spec"]["containers"][0]
    return m, c, {v["mountPath"]: v for v in c["volumeMounts"]}


def amount(value: str) -> float:
    """A Kubernetes quantity as a number."""
    units = {"m": 1e-3, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "k": 1e3, "M": 1e6, "G": 1e9}
    unit = next((u for u in sorted(units, key=len, reverse=True) if value.endswith(u)), "")
    return float(value.removesuffix(unit)) * units.get(unit, 1)


# ---- the manifest ----
def test_the_pod_holds_no_key_and_no_service_account_token(conf, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", OPENAI)
    m, c, _ = pod()
    text = json.dumps(m)
    assert KEY not in text and OPENAI not in text and "secretKeyRef" not in text and "envFrom" not in c
    assert not any("KEY" in e["name"] or "TOKEN" in e["name"] for e in c["env"])
    assert m["spec"]["automountServiceAccountToken"] is False and m["spec"]["enableServiceLinks"] is False
    assert all(
        "secret" not in v and "hostPath" not in v and "projected" not in v for v in m["spec"]["volumes"]
    )


def test_the_pod_meets_the_restricted_level(conf):
    for harness in ({}, {"network": "on", "sandbox": "read-only", "approval": "never"}):
        m, c, _ = pod(**harness)
        spec, own = m["spec"], c["securityContext"]
        assert spec["securityContext"]["runAsNonRoot"] is True and spec["securityContext"]["runAsUser"] != 0
        assert spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        assert own["allowPrivilegeEscalation"] is False and own["capabilities"]["drop"] == ["ALL"]
        assert (
            own["readOnlyRootFilesystem"] is True
            and not own.get("privileged")
            and "add" not in own["capabilities"]
        )
        assert not any(spec.get(x) for x in ("hostNetwork", "hostPID", "hostIPC"))
        assert spec["restartPolicy"] == "Never"


def test_the_pod_sees_only_its_runs_folder_and_git_is_read_only(conf):
    _, _, mounts = pod()
    runs = {path: m for path, m in mounts.items() if m["name"] == "runs"}
    assert all(
        m["subPath"].startswith("threads/ws/task/") for m in runs.values()
    ), "never another run's folder"
    assert runs["/work/repo"]["subPath"] == "threads/ws/task/repo" and not runs["/work/repo"].get("readOnly")
    assert runs["/work/repo/.git"]["subPath"] == "threads/ws/task/repo/.git"
    assert runs["/work/repo/.git"]["readOnly"] is True
    assert "/work/.codex" in runs and not any(".marketplaces" in path for path in runs)
    (settings().runs_dir / "threads/ws/task/.marketplaces").mkdir()
    _, _, mounts = pod()
    assert mounts["/work/.marketplaces"]["readOnly"] is True
    _, _, mounts = pod(sandbox="read-only")
    assert mounts["/work/repo"]["readOnly"] is True and not mounts["/work/.codex"].get("readOnly")
    m, _, _ = pod()
    claims = [
        v["persistentVolumeClaim"]["claimName"] for v in m["spec"]["volumes"] if "persistentVolumeClaim" in v
    ]
    assert claims == ["runs-claim"]


def test_the_labels_carry_the_network_choice(conf):
    for harness, want in (({}, "off"), ({"network": "off"}, "off"), ({"network": "on"}, "on")):
        m, _, _ = pod(**harness)
        labels = m["metadata"]["labels"]
        assert labels["oce-svc/network"] == want and labels["app.kubernetes.io/name"] == "oce-sandbox"
        assert m["metadata"]["namespace"] == "boxes"
        policy = box(**harness).policy()
        assert policy == {
            "type": "externalSandbox",
            "networkAccess": "enabled" if want == "on" else "restricted",
        }


def test_limits_and_image_come_from_the_sandbox(conf, monkeypatch):
    m, c, _ = pod(cpus="1.5", memory="6g", image="registry.acme.com/java:21", timeout_s=600)
    assert (
        c["resources"]["limits"] == {"cpu": "1.5", "memory": "6Gi"}
        and c["image"] == "registry.acme.com/java:21"
    )
    assert m["spec"]["activeDeadlineSeconds"] > 600, "a forgotten Pod ends on its own, after its run"
    assert pod(memory="900m")[1]["resources"]["limits"]["memory"] == "900Mi"
    m, c, _ = pod()
    assert c["image"] == "registry.acme.com/sandbox:1" and set(c["resources"]["limits"]) >= {"cpu", "memory"}
    assert all("sizeLimit" in v["emptyDir"] for v in m["spec"]["volumes"] if "emptyDir" in v)
    for part in ("cpu", "memory"):
        assert amount(c["resources"]["requests"][part]) <= amount(c["resources"]["limits"][part])


@pytest.mark.parametrize("small", [{"memory": "256m"}, {"cpus": "0.1"}])
def test_a_small_sandbox_asks_for_no_more_than_its_limit(conf, small):
    res = pod(**small)[1]["resources"]
    for part in ("cpu", "memory"):
        assert amount(res["requests"][part]) <= amount(res["limits"][part])


def test_settings_of_the_installation(conf, monkeypatch):
    m, _, _ = pod()
    assert not {"imagePullSecrets", "affinity"} & m["spec"].keys() and "ownerReferences" not in m["metadata"]
    monkeypatch.setattr(conf, "sandbox_pull_secret", "regcred")
    monkeypatch.setattr(conf, "sandbox_colocate", True)
    monkeypatch.setenv("POD_NAME", "oce-svc-0")
    monkeypatch.setenv("POD_UID", "uid-1")
    m, _, _ = pod()
    assert m["spec"]["imagePullSecrets"] == [{"name": "regcred"}]
    assert "podAffinity" in m["spec"]["affinity"]
    owner = m["metadata"]["ownerReferences"][0]
    assert (owner["kind"], owner["name"], owner["uid"]) == ("Pod", "oce-svc-0", "uid-1")


# ---- its life ----
def test_open_makes_the_pod_waits_and_hands_the_key_over_stdin(cluster):
    cluster.script(
        "codex",
        f"#!{sys.executable}\nimport os, sys\n"
        'print(os.environ["DOUBLEA_MCP_KEY"], sys.argv[1:], sys.stdin.read())',
    )
    b = box()

    async def main():
        argv = await b.open()
        p = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
        )
        return argv, (await p.communicate(b.preamble + b'{"id": 1}\n'))[0].decode()

    argv, said = asyncio.run(main())
    assert (
        said.split("\n")[0] == f"{KEY} ['app-server'] " + '{"id": 1}'
    ), "Codex gets the key, and its stdin untouched"
    assert KEY not in " ".join(argv) and KEY not in (cluster.folder / "calls").read_text()
    verbs = [args[0] for args, _ in cluster.calls()]
    assert verbs[:3] == ["delete", "create", "wait"], "a Pod left from a start that was cut off goes first"
    made = json.loads(cluster.calls("create")[0][1])
    name = made["metadata"]["name"]
    assert "r1" in name and all(
        f"pod/{name}" in args or name in args for args, _ in cluster.calls() if args[0] != "create"
    )
    assert all("boxes" in args for args, _ in cluster.calls() if args[0] != "create")


def test_close_deletes_the_pod_and_never_raises(cluster):
    asyncio.run(box().close())
    args, _ = cluster.calls("delete")[0]
    assert "--ignore-not-found" in args and any("r1" in a for a in args)
    cluster.set("fail.delete", "the server is gone")
    asyncio.run(box().close())


WAITS = {
    "containerStatuses": [{"state": {"waiting": {"reason": "ImagePullBackOff", "message": "no such image"}}}]
}
FULL = {
    "conditions": [
        {"status": "False", "reason": "Unschedulable", "message": "0/3 nodes: insufficient memory"},
        {"status": "True", "reason": "Fine", "message": "ok"},
    ]
}


@pytest.mark.parametrize(
    ("status", "said"),
    [(WAITS, "ImagePullBackOff: no such image"), (FULL, "Unschedulable: 0/3 nodes: insufficient memory")],
)
def test_a_pod_that_does_not_start_says_why(cluster, status, said):
    cluster.set("fail.wait", "timed out waiting for the condition")
    cluster.set("out.get", {"status": status})
    with pytest.raises(SandboxError, match="did not start") as e:
        asyncio.run(box().open())
    assert said in str(e.value) and "Fine" not in str(e.value)


def test_a_pod_that_failed_for_good_is_not_waited_for(cluster):
    cluster.set("failed")
    cluster.set("fail.wait", "timed out")  # `Ready` never comes
    dead = {"reason": "StartError", "message": "exec format error", "exitCode": 128}
    cluster.set(
        "out.get", {"status": {"phase": "Failed", "containerStatuses": [{"state": {"terminated": dead}}]}}
    )
    with pytest.raises(SandboxError, match="StartError: exec format error"):
        asyncio.run(asyncio.wait_for(box().open(), 20))


@pytest.mark.parametrize("answer", ["", "not json", {"status": {}}, {"status": {"containerStatuses": None}}])
def test_without_a_reason_the_error_of_the_wait_is_shown(cluster, answer):
    cluster.set("fail.wait", "timed out waiting for the condition")
    cluster.set("out.get", answer)
    with pytest.raises(SandboxError, match="timed out waiting for the condition"):
        asyncio.run(box().open())


def test_a_refused_pod_and_a_missing_or_stuck_kubectl(cluster, monkeypatch, tmp_path):
    cluster.set("fail.create", 'pods "x" is forbidden: exceeded quota')
    with pytest.raises(SandboxError, match="exceeded quota"):
        asyncio.run(box().open())
    cluster.set("hang.get")
    with pytest.raises(SandboxError, match="no answer within"):
        asyncio.run(sandbox._kubectl("get", wait_s=0.3))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SandboxError, match="kubectl is not installed"):
        asyncio.run(box().open())


# ---- a whole run ----
def run_in_pod(tmp_path, monkeypatch, cluster) -> tuple[object, list, list[dict]]:
    log = tmp_path / "fake.jsonl"
    monkeypatch.setenv("FAKE_LOG", str(log))
    cluster.script("codex", f'#!/bin/sh\nexec {sys.executable} {FAKE_CODEX} "$@"\n')
    events: list = []
    ctx = ctx_for(uuid.uuid4(), None, "build it", events)
    ctx.secrets = {"mcp_key": KEY}
    asyncio.run(codex.execute(ctx))
    return ctx, events, [json.loads(x) for x in log.read_text().splitlines()]


def test_a_run_in_a_pod_never_gets_the_openai_key(tmp_path, monkeypatch, cluster):
    ctx, events, asked = run_in_pod(tmp_path, monkeypatch, cluster)
    assert ctx.text == "done"
    by = {x["method"]: x["params"] for x in asked}
    assert (
        by["account/login/start"]["apiKey"] == KEY
    ), "Codex logs in to oce-svc's model proxy with the run's key"
    assert by["turn/start"]["sandboxPolicy"]["type"] == "externalSandbox"
    files = [p for p in settings().runs_dir.rglob("*") if p.is_file()]
    config = next(p for p in files if p.name == "config.toml").read_text()
    assert settings().model_proxy_url in config and settings().model_proxy_url.startswith(
        "http://oce-svc:8102/"
    )
    for text in [json.dumps(asked), json.dumps(events), (cluster.folder / "calls").read_text(),
                 *(p.read_text(errors="replace") for p in files)]:  # fmt: skip
        assert OPENAI not in text
    assert KEY not in (cluster.folder / "calls").read_text() and all(
        KEY not in p.read_text(errors="replace") for p in files
    )
    assert [args[0] for args, _ in cluster.calls()][-1] == "delete", "the Pod goes with its run"


def test_a_pod_that_did_not_start_is_deleted_and_the_run_fails(tmp_path, monkeypatch, cluster):
    cluster.set("fail.wait", "timed out waiting for the condition")
    cluster.set("out.get", {"status": WAITS})
    with pytest.raises(SandboxError, match="no such image"):
        run_in_pod(tmp_path, monkeypatch, cluster)
    assert [args[0] for args, _ in cluster.calls()][-1] == "delete"


@pytest.mark.parametrize(
    ("driver", "approval", "sent"),
    [
        ("kubernetes", "on-request", "untrusted"),  # no inner sandbox to ask to leave: Codex would never ask
        ("kubernetes", "every-write", "untrusted"),
        ("kubernetes", "never", "never"),
        ("docker", "on-request", "on-request"),
        ("docker", "never", "never"),
    ],
)
@pytest.mark.parametrize("prev", [None, "th_1"])
def test_what_codex_is_told_to_ask_about(conf, monkeypatch, driver, approval, sent, prev):
    monkeypatch.setattr(conf, "sandbox_driver", driver)
    ctx, asked = ctx_for(uuid.uuid4(), None, "m", []), []
    ctx.harness["approval"] = approval

    async def request(method, params, wait_s=0):
        asked.append((method, params["approvalPolicy"]))
        assert params["config"] == {
            "web_search": "disabled"
        }, "a repository cannot turn it on: the proxy refuses it"
        return {"thread": {"id": "th_1"}}

    run = codex.CodexRun(ctx)
    run.box, run.server = box(approval=approval), SimpleNamespace(request=request)
    asyncio.run(codex._open_thread(ctx, run, prev, None))
    assert asked == [("thread/resume" if prev else "thread/start", sent)]


def test_the_docker_driver_is_the_default_and_keeps_keys_off_its_command_line(conf, monkeypatch):
    monkeypatch.setattr(conf, "sandbox_driver", "docker")
    b = box(network="on")
    assert not b.model_proxy and b.mode() == "workspace-write" and b.policy()["networkAccess"] is True
    argv = b.argv()
    assert KEY not in " ".join(argv) and "DOUBLEA_MCP_KEY" in argv and "ALL" in argv and "--read-only" in argv
    assert WS not in " ".join(argv)
