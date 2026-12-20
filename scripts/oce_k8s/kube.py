"""kubectl and helm against one named context. Secret values travel over stdin, never on a command line."""

import base64
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Stop(SystemExit):
    """A message for the person, and exit 1."""


def say(text: str) -> None:
    print(text, flush=True)


def tool(name: str) -> str:
    own = ROOT / ".tools/bin" / name
    found = str(own) if own.exists() else shutil.which(name)
    if not found:
        raise Stop(f"{name} is missing: `make oce-tools` puts it into .tools/bin")
    return found


def run(argv: list[str], stdin: str | None = None, check: bool = True, cwd: Path | None = None) -> str:
    p = subprocess.run(argv, input=stdin, capture_output=True, text=True, cwd=cwd, check=False)
    if p.returncode and check:
        raise Stop(
            f"{Path(argv[0]).name} {' '.join(argv[1:5])} … failed:\n{(p.stderr or p.stdout).strip()[-2500:]}"
        )
    return p.stdout if not p.returncode else ""


class Kube:
    def __init__(self, context: str):
        self.context = context

    def ctl(self, *args: str, stdin: str | None = None, check: bool = True) -> str:
        return run([tool("kubectl"), "--context", self.context, *args], stdin, check)

    def helm(self, *args: str, stdin: str | None = None, check: bool = True) -> str:
        return run([tool("helm"), "--kube-context", self.context, *args], stdin, check)

    def get(self, *args: str) -> dict | None:
        """The object(s) as JSON, or None when there is none."""
        out = self.ctl("get", *args, "--ignore-not-found", "-o", "json")
        return json.loads(out) if out.strip() else None

    def apply(self, *objects: dict) -> None:
        self.ctl("apply", "--server-side", "--force-conflicts", "--field-manager=oce-k8s", "-f", "-",
                 stdin=json.dumps({"apiVersion": "v1", "kind": "List", "items": list(objects)}))  # fmt: skip

    # ---------- Secrets ----------
    def secret(self, ns: str, name: str) -> dict[str, str]:
        found = self.get("secret", name, "-n", ns)
        return {k: base64.b64decode(v).decode() for k, v in ((found or {}).get("data") or {}).items()}

    def put_secret(
        self, ns: str, name: str, values: dict[str, str], note: dict[str, str] | None = None
    ) -> None:
        data = {k: base64.b64encode(v.encode()).decode() for k, v in values.items()}
        self.apply({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": ns, "annotations": note or {}},
                    "data": data})  # fmt: skip

    def keep_secret(self, ns: str, name: str, make: dict[str, str]) -> dict[str, str]:
        """Made once; what is there stays. A key that is new in this version is added."""
        have = self.secret(ns, name)
        if missing := {k: v for k, v in make.items() if k not in have}:
            self.put_secret(ns, name, have | missing)
            say(f"  Secret {ns}/{name}: {'added ' + ', '.join(missing) if have else 'created'}")
        return have | missing

    def rollout(self, ns: str, what: str, wait_s: int = 600) -> None:
        try:
            self.ctl("rollout", "status", what, "-n", ns, f"--timeout={wait_s}s")
        except Stop as e:
            raise Stop(f"{e}\n{self.why(ns)}") from None

    def why(self, ns: str) -> str:
        """What the Pods of a namespace wait for: no such image, no room on a node, a crash."""
        out = []
        for pod in (self.get("pods", "-n", ns) or {}).get("items", []):
            st, name = pod["status"], pod["metadata"]["name"]
            for c in [*st.get("initContainerStatuses", []), *st.get("containerStatuses", [])]:
                w = (c.get("state") or {}).get("waiting") or {}
                if w.get("reason") not in (None, "PodInitializing", "ContainerCreating"):
                    out.append(f"{name}/{c['name']}: {w['reason']} {w.get('message', '')}")
            for c in st.get("conditions", []):
                if c["type"] == "PodScheduled" and c["status"] == "False":
                    out.append(f"{name}: {c.get('message', '')}")
        return "\n".join(f"  {line[:400]}" for line in out)

    def once(self, ns: str, name: str, spec: dict, labels: dict[str, str] | None = None, wait_s: int = 300) -> tuple[bool, str]:  # fmt: skip
        """Run a Pod to its end: (it succeeded, its log or why it did not start). It is deleted again."""
        self.ctl("delete", "pod", name, "-n", ns, "--ignore-not-found", "--wait=true")
        self.apply({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": ns, "labels": labels or {}},
                    "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "enableServiceLinks": False} | spec})  # fmt: skip
        try:
            end = time.monotonic() + wait_s
            while True:
                phase = (self.get("pod", name, "-n", ns) or {}).get("status", {}).get("phase")
                if phase in ("Succeeded", "Failed"):
                    return phase == "Succeeded", self.ctl("logs", name, "-n", ns, check=False).strip()
                if time.monotonic() > end:
                    return False, f"the Pod {ns}/{name} did not end in {wait_s} s\n{self.why(ns)}"
                time.sleep(1)
        finally:
            self.ctl("delete", "pod", name, "-n", ns, "--ignore-not-found", "--wait=false")

    def release(self, ns: str, name: str) -> str | None:
        """The state of a Helm release (`deployed`, `failed`, `pending-…`), or None."""
        rows = json.loads(self.helm("list", "-n", ns, "-a", "-o", "json") or "[]")
        return next((r["status"] for r in rows if r["name"] == name), None)

    @contextlib.contextmanager
    def forward(self, ns: str, target: str, port: int):
        """`with kube.forward(ns, "svc/x", 8080) as url` through the Kubernetes API, as the cluster admin."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            local = s.getsockname()[1]
        p = subprocess.Popen([tool("kubectl"), "--context", self.context, "port-forward", "-n", ns, target, f"{local}:{port}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)  # fmt: skip
        try:
            for _ in range(150):
                if p.poll() is not None:
                    raise Stop(
                        f"port-forward to {target}: {(p.stderr.read() if p.stderr else '').strip()[-500:]}"
                    )
                with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", local), 1):
                    break
                time.sleep(0.2)
            yield f"http://127.0.0.1:{local}"
        finally:
            p.terminate()
            p.wait(10)


# a port-forward is on this computer: a company proxy must not see it, or the key in it
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http(
    method: str, url: str, key: str | None = None, body: dict | None = None, timeout: int = 60
) -> tuple[int, dict]:
    """(status, JSON) over a port-forward. The answer of an error is returned too; no answer is status 0."""
    req = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"content-type": "application/json"} if body is not None else {})  # fmt: skip
    if key:
        req.add_header("x-api-key", key)
    try:
        with LOCAL.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        with contextlib.suppress(ValueError):
            return e.code, json.loads(e.read() or b"{}")
        return e.code, {}
    except OSError, ValueError:
        return 0, {}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, "").strip() or default


def need(name: str, what: str) -> str:
    if not (v := env(name)):
        raise Stop(f"{name} is not set: {what} (services/oce-svc/docs/OCE-API.md#deploy)")
    return v


def warn(text: str) -> None:
    print(f"! {text}", file=sys.stderr, flush=True)
