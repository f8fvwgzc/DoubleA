"""Where Codex runs (SANDBOX_DRIVER, docs/codex.md): a container on this host, or a Pod (R91).

docker: the container is the outer wall and Codex's own sandbox (bubblewrap) the inner one.
Both mount only the parts of the run's folder that Codex needs, with `.git` and the plugins read-only: a command that
a person approved runs outside Codex's own sandbox, and oce-svc runs git in the checkout afterwards.
On Linux a mounted folder keeps its owner, so the container runs as the user of oce-svc (Docker Desktop hides owners).
kubernetes: one Pod per run in SANDBOX_NAMESPACE. The Pod Security level `restricted` allows no user namespaces, so
Codex's own sandbox cannot start there: the Pod is the wall. It gets no service account token, no OpenAI key (the
model calls go through features/model_proxy.py with the run's own key), and the NetworkPolicies of manifests/ allow it
oce-svc alone, or also the internet when the harness has `network: on`.
"""

import asyncio
import contextlib
import json
import logging
import os
import sys
from pathlib import Path

from ..config import settings
from .base import HOLD_MAX_S

log = logging.getLogger("oce.sandbox")
LINUX = sys.platform == "linux"
AGENT = 1000  # the user of the sandbox image, and its group
READY_S = 300  # the first Pod on a node pulls the image


class SandboxError(RuntimeError):
    pass


class Docker:
    """`docker run -i`, or CODEX_CMD for tests."""

    model_proxy = False
    preamble = b""

    def __init__(self, run_id: str, run_dir: Path, h: dict):
        self.run_id, self.run_dir, self.h = run_id, run_dir, h

    def mounts(self) -> list[tuple[str, bool]]:
        """What the sandbox sees of the run's folder, under /work: (path, read-only)."""
        out = [("repo", False), ("repo/.git", True), (".codex", False)]
        if (self.run_dir / ".marketplaces").is_dir():
            out.append((".marketplaces", True))
        return out

    def user(self) -> tuple[int, int]:
        """(uid, gid) of Codex. Never root: `_give` makes the folder the image's user's then."""
        own = LINUX and os.getuid() not in (0, AGENT)
        return (os.getuid(), os.getgid()) if own else (AGENT, AGENT)

    def _give(self) -> None:
        """The run's folder to the image's user. By folder descriptors and never through a link: an agent wrote it."""
        for top in {path.partition("/")[0] for path, _ in self.mounts()}:
            for _, _, files, at in os.fwalk(self.run_dir / top):
                os.chown(at, AGENT, AGENT)
                for name in files:
                    with contextlib.suppress(FileNotFoundError):
                        os.chown(name, AGENT, AGENT, dir_fd=at, follow_symlinks=False)

    def argv(self) -> list[str]:
        s, h = settings(), self.h
        image = h.get("image") or s.sandbox_image
        if s.codex_cmd:  # tests: a JSON list with {run} {dir} {image}
            return [a.format(run=self.run_id, dir=self.run_dir, image=image) for a in json.loads(s.codex_cmd)]
        volumes = [x for path, ro in self.mounts()
                   for x in ("-v", f"{self.run_dir / path}:/work/{path}{':ro' if ro else ''}")]  # fmt: skip
        uid, gid = self.user()
        # an id that the image does not know has no home there
        who = [] if uid == AGENT else ["--user", f"{uid}:{gid}", "-e", "HOME=/home/agent"]
        return [
            "docker", "run", "-i", "--rm", "--name", f"oce-run-{self.run_id}",
            "--add-host", "host.docker.internal:host-gateway",
            "--cpus", h.get("cpus") or s.sandbox_cpus, "--memory", h.get("memory") or s.sandbox_memory,
            "--pids-limit", "1024",
            # The container is the outer wall; Codex's bubblewrap sandbox is the inner one (writes only in the repo,
            # network per harness). No capabilities, read-only image, seccomp = Docker default + user namespaces.
            "--security-opt", "no-new-privileges", "--cap-drop", "ALL",
            "--security-opt", f"seccomp={s.seccomp_path}",
            "--read-only", "--tmpfs", "/tmp", "--tmpfs", f"/home/agent:uid={uid},gid={gid},mode=0755", *who,
            "-e", "CODEX_HOME=/work/.codex", "-e", "DOUBLEA_MCP_KEY",
            *volumes, "-w", "/work/repo", image, "codex", "app-server",
        ]  # fmt: skip

    async def open(self) -> list[str]:
        if LINUX and os.getuid() == 0 and not settings().codex_cmd:
            await asyncio.to_thread(self._give)
        return self.argv()

    async def close(self) -> None:
        if not settings().codex_cmd:
            await _quiet("docker", "rm", "-f", f"oce-run-{self.run_id}")

    def mode(self) -> str:
        return self.h.get("sandbox") or "workspace-write"

    def approval(self, policy: str) -> str:
        """Codex's approvalPolicy for the one that the harness wants."""
        return policy

    def policy(self) -> dict:
        if self.h.get("sandbox") == "read-only":
            return {"type": "readOnly"}
        return {"type": "workspaceWrite", "writableRoots": ["/work/repo"],
                "networkAccess": self.h.get("network") == "on"}  # fmt: skip


class Kubernetes(Docker):
    model_proxy = True

    def __init__(self, run_id: str, run_dir: Path, h: dict, mcp_key: str = ""):
        super().__init__(run_id, run_dir, h)
        self.name = f"oce-run-{run_id}"
        # the run's key goes over stdin: an argument or the Pod's spec could be read by others in the cluster
        self.preamble = mcp_key.encode() + b"\n"

    def mode(self) -> str:
        return "danger-full-access"  # no inner sandbox; `policy` says that this Pod is one

    def approval(self, policy: str) -> str:
        # `on-request` asks to leave Codex's own sandbox. There is none here, so it would run nearly all unasked
        return "untrusted" if policy == "on-request" else policy

    def policy(self) -> dict:
        return {
            "type": "externalSandbox",
            "networkAccess": "enabled" if self.h.get("network") == "on" else "restricted",
        }

    def manifest(self) -> dict:
        s, h = settings(), self.h
        sub = str(self.run_dir.relative_to(s.runs_dir))
        # no inner sandbox here, so `read-only` is the mount's job
        closed = h.get("sandbox") == "read-only"
        limits = {
            "cpu": h.get("cpus") or s.sandbox_cpus,
            "memory": _memory(h.get("memory") or s.sandbox_memory),
        }
        # a request above the limit is refused, and a namespace's sandbox may be small
        wanted = {"cpu": s.sandbox_request_cpu, "memory": s.sandbox_request_memory}
        requests = {part: min(value, limits[part], key=_amount) for part, value in wanted.items()}
        mounts = [{"name": "runs", "mountPath": f"/work/{path}", "subPath": f"{sub}/{path}",
                   "readOnly": ro or closed and path == "repo"} for path, ro in self.mounts()]  # fmt: skip
        mounts += [{"name": "tmp", "mountPath": "/tmp"}, {"name": "home", "mountPath": "/home/agent"}]
        spec = {
            "restartPolicy": "Never", "automountServiceAccountToken": False, "enableServiceLinks": False,
            "serviceAccountName": s.sandbox_service_account, "terminationGracePeriodSeconds": 2,
            "activeDeadlineSeconds": int(h.get("timeout_s") or 3600) + int(HOLD_MAX_S) + 900,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000, "fsGroup": 1000,
                                "fsGroupChangePolicy": "OnRootMismatch", "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{
                "name": "codex", "image": h.get("image") or s.sandbox_image, "imagePullPolicy": "IfNotPresent",
                "command": ["sleep", "infinity"], "workingDir": "/work/repo",
                "env": [{"name": "CODEX_HOME", "value": "/work/.codex"}, {"name": "HOME", "value": "/home/agent"}],
                "resources": {"limits": limits, "requests": requests},
                "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                    "capabilities": {"drop": ["ALL"]}},
                "volumeMounts": mounts,
            }],
            "volumes": [{"name": "runs", "persistentVolumeClaim": {"claimName": s.sandbox_claim}},
                        {"name": "tmp", "emptyDir": {"sizeLimit": "4Gi"}},
                        {"name": "home", "emptyDir": {"sizeLimit": "8Gi"}}],
        }  # fmt: skip
        if s.sandbox_pull_secret:
            spec["imagePullSecrets"] = [{"name": s.sandbox_pull_secret}]
        if s.sandbox_colocate:  # a ReadWriteOnce claim: only the node of oce-svc has it
            spec["affinity"] = {"podAffinity": {"requiredDuringSchedulingIgnoredDuringExecution": [{
                "labelSelector": {"matchLabels": {"app.kubernetes.io/name": "oce-svc"}},
                "topologyKey": "kubernetes.io/hostname"}]}}  # fmt: skip
        meta: dict = {"name": self.name, "namespace": s.sandbox_namespace, "labels": {
            "app.kubernetes.io/name": "oce-sandbox", "app.kubernetes.io/part-of": "oce-svc",
            "oce-svc/network": "on" if h.get("network") == "on" else "off"}}  # fmt: skip
        if (pod := os.environ.get("POD_NAME")) and (uid := os.environ.get("POD_UID")):
            # oce-svc's Pod goes, its sandboxes go: nothing talks to them any more
            meta["ownerReferences"] = [{"apiVersion": "v1", "kind": "Pod", "name": pod, "uid": uid}]
        return {"apiVersion": "v1", "kind": "Pod", "metadata": meta, "spec": spec}

    async def open(self) -> list[str]:
        ns = settings().sandbox_namespace
        await self.close()  # a Pod of this name is left from a start that was cut off
        await _kubectl("create", "-f", "-", stdin=json.dumps(self.manifest()).encode())
        until = lambda what: asyncio.create_task(_kubectl("wait", "-n", ns, f"pod/{self.name}", f"--for={what}",  # noqa: E731
                                                          f"--timeout={READY_S}s", wait_s=READY_S + 15))  # fmt: skip
        ready, over = until("condition=Ready"), until("jsonpath={.status.phase}=Failed")
        try:
            await asyncio.wait({ready, over}, return_when=asyncio.FIRST_COMPLETED)
            if not ready.done() and over.exception() is None:
                raise SandboxError("it ended at once")
            await ready
        except SandboxError as e:
            raise SandboxError(f"the sandbox Pod did not start: {await self.why() or e}") from None
        finally:
            for t in (ready, over):
                t.cancel()
            await asyncio.gather(ready, over, return_exceptions=True)
        # a volume may show its files under another owner (NFS, EFS), and git refuses to look at those
        start = ("IFS= read -r DOUBLEA_MCP_KEY; export DOUBLEA_MCP_KEY; "
                 "git config --global --add safe.directory '*' 2>/dev/null; "
                 # Kubernetes has no limit on processes for a Pod, only the kubelet (podPidsLimit). This one counts all
                 # sandboxes of the node together: it saves the node, not one sandbox from another
                 "ulimit -u 16384 2>/dev/null || ulimit -p 16384; exec codex app-server")  # fmt: skip
        return ["kubectl", "exec", "-i", "-n", ns, self.name, "-c", "codex", "--", "sh", "-c", start]

    async def why(self) -> str:
        """The cluster's reason why the Pod is not ready (no such image, no room on a node)."""
        with contextlib.suppress(SandboxError, ValueError, KeyError):
            pod = json.loads(
                await _kubectl("get", "pod", "-n", settings().sandbox_namespace, self.name, "-o", "json")
            )
            st = pod.get("status") or {}
            states = [c.get("state") or {} for c in st.get("containerStatuses") or []]
            waits = [w for state in states if (w := state.get("waiting") or state.get("terminated"))]
            waits += [
                c for c in st.get("conditions") or [] if c.get("status") == "False" and c.get("message")
            ]
            return "; ".join(f"{w.get('reason')}: {w.get('message') or ''}" for w in waits)[:600]
        return ""

    async def close(self) -> None:
        with contextlib.suppress(SandboxError):
            await _kubectl("delete", "pod", "-n", settings().sandbox_namespace, self.name, "--ignore-not-found",
                           "--grace-period=2", "--wait=true", "--timeout=30s", wait_s=40)  # fmt: skip


def _memory(value: str) -> str:
    """Docker's `4g` is Kubernetes' `4Gi`."""
    return value[:-1] + {"g": "Gi", "m": "Mi"}[value[-1]] if value[-1] in "gm" else value


def larger(asked: str, most: str, memory: bool = False) -> bool:
    """Is this size of a sandbox above the most that is allowed? As the settings and the API write them."""
    a, b = (_memory(asked), _memory(most)) if memory else (asked, most)
    return _amount(a) > _amount(b)


def _amount(value: str) -> float:
    """A Kubernetes quantity as a number, to compare two of them."""
    units = {"m": 1e-3, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40}  # fmt: skip
    number = value.rstrip("KMGTikm")
    return float(number) * units.get(value.removeprefix(number), 1)


async def _quiet(*argv: str) -> None:
    with contextlib.suppress(Exception):
        p = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.DEVNULL,
                                                 stderr=asyncio.subprocess.DEVNULL)  # fmt: skip
        await p.wait()


async def _kubectl(*args: str, stdin: bytes | None = None, wait_s: float = 60) -> str:
    try:
        p = await asyncio.create_subprocess_exec(
            "kubectl", *args, stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)  # fmt: skip
    except FileNotFoundError:
        raise SandboxError("kubectl is not installed in this image") from None
    try:
        out, err = await asyncio.wait_for(p.communicate(stdin), wait_s)
    except BaseException as e:
        with contextlib.suppress(ProcessLookupError):
            p.kill()
        if isinstance(e, TimeoutError):
            raise SandboxError(f"kubectl {args[0]} gave no answer within {wait_s:g} s") from None
        raise
    if p.returncode:
        raise SandboxError(f"kubectl {args[0]}: {err.decode(errors='replace').strip()[-500:]}")
    return out.decode(errors="replace")


def box(run_id: str, run_dir: Path, h: dict, mcp_key: str) -> Docker:
    if settings().sandbox_driver == "kubernetes":
        return Kubernetes(run_id, run_dir, h, mcp_key)
    return Docker(run_id, run_dir, h)
