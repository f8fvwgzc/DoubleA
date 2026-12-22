"""Does it work? oce-svc's API, the bootstrap file, the walls of the sandboxes, and the Console as a browser sees it."""

import json
import time
import urllib.error

import cluster
from console import origin, signed_in
from control_plane import API
from database import DATA, SVC, bundled
from kube import Kube, env, http, say
from memory import OCE


def check(kube: Kube) -> bool:
    return all([_api(kube), _walls(kube), _console(kube)])


def tell(good: bool, text: str) -> bool:
    say(f"{'ok  ' if good else 'FAIL'}  {text}")
    return good


def _api(kube: Kube, wait_s: int = 180) -> bool:
    key = kube.secret(SVC, "oce-svc").get("OCE_ADMIN_KEY", "")
    end = time.monotonic() + wait_s
    with kube.forward(SVC, "svc/oce-svc", 8102) as url:
        while True:
            status, got = http("GET", f"{url}/v1/status", key)
            code, boot = http("GET", f"{url}/v1/bootstrap", key)
            fine = status == 200 and got.get("ok") is True
            ready = code == 200 and boot.get("state") == "ready"
            if boot.get("state") == "failed":  # oce-svc tries again by itself: OCE may only have been late
                end = min(end, time.monotonic() + 60)
            if (fine and ready) or time.monotonic() > end:
                break
            time.sleep(2)
    down = {k: v for k, v in (got.get("parts") or {}).items() if v != "ok"}
    a = tell(fine, f"oce-svc API: {status}{'' if fine else ' ' + json.dumps(down or got)[:800]}")
    why = {"running": "still being applied, run `CMD=check` again"}.get(boot.get("state") or "", json.dumps(boot.get("errors") or {}, ensure_ascii=False)[:1500])  # fmt: skip
    return tell(ready, f"bootstrap file: {boot.get('state') or code}{'' if ready else ': ' + why}") and a


def address(kube: Kube, ns: str, name: str) -> str:
    return json.loads(kube.ctl("get", "svc", name, "-n", ns, "-o", "json"))["spec"]["clusterIP"]


def _walls(kube: Kube) -> bool:
    """From a Pod like a sandbox with `network: on`. Some network plugins accept NetworkPolicies and ignore them."""
    pods = (kube.get("pods", "-n", SVC, "-l", "app.kubernetes.io/name=oce-svc") or {}).get("items", [])
    own = next((p["status"]["podIP"] for p in pods if p["status"].get("podIP")), "")
    closed = {"the Kubernetes API": (address(kube, "default", "kubernetes"), 443), "the API of OpenClaw Enterprise": (address(kube, OCE, API), 8080),
              "the metadata address of the cloud": ("169.254.169.254", 80)}  # fmt: skip
    if bundled():
        closed |= {
            "Postgres": (address(kube, DATA, "oce-postgres"), 5432),
            "Redis": (address(kube, DATA, "oce-redis"), 6379),
        }
    tests = "\n".join(f"open {ip} {port} && echo '{name}'" for name, (ip, port) in closed.items())
    script = f"""open() {{ timeout 4 bash -c "</dev/tcp/$1/$2" 2>/dev/null; }}
sleep 5
for i in $(seq 10); do open {own} 8102 && break; sleep 2; done
open {own} 8102 || echo 'NOT oce-svc'
getent hosts kubernetes.default.svc >/dev/null || echo 'NOT DNS'
{tests}
exit 0"""
    spec = {
        "containers": [{"name": "walls", "image": env("SANDBOX_IMAGE", "doublea-sandbox:0.177.4"), "command": ["bash", "-c", script],
                        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}}],
        "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
        "imagePullSecrets": [{"name": s}] if (s := env("SANDBOX_PULL_SECRET")) else [],
    }  # fmt: skip
    labels = {"app.kubernetes.io/name": "oce-sandbox", "oce-svc/network": "on"}
    fine, log = kube.once(
        SVC, "oce-walls-check", spec, labels, wait_s=900
    )  # the first one pulls the sandbox image
    if not fine:
        return tell(False, f"sandbox: {log[:800]}")
    reached = log.splitlines()
    if "NOT oce-svc" in reached:
        return tell(
            False, "sandbox: it cannot reach oce-svc, so no task can work (NetworkPolicy oce-svc/oce-sandbox)"
        )
    if "NOT DNS" in reached:
        return tell(False, "sandbox: `network: on` has no DNS. Set OCE_DNS_CIDRS to the address of your DNS cache, e.g. 169.254.20.10/32")  # fmt: skip
    return tell(not reached, "sandbox: starts, reaches oce-svc and nothing else in the cluster" if not reached else
                f"sandbox: it reaches {', '.join(reached)}. This cluster does not enforce NetworkPolicies: give no tasks to Codex before it does")  # fmt: skip


def _console(kube: Kube, wait_s: int = 60) -> bool:
    end = time.monotonic() + wait_s
    while True:
        try:
            with signed_in(kube) as call:
                page, (status, got) = call("GET", "/console/")[0], call("GET", "/namespaces")
                names = [n["name"] for n in got["data"]]
            break
        except (OSError, KeyError) as e:  # PermissionError too
            if isinstance(e, urllib.error.URLError) and time.monotonic() < end:
                time.sleep(5)
                continue
            if env("OCE_DOMAIN").endswith(".localhost"):
                return tell(False, f"Console {origin()}/console/: {type(e).__name__}: {str(e)[:300]}")
            to = ", ".join(cluster.entry(kube)) if env("OCE_EDGE", "gateway") == "gateway" else "your ingress"
            return tell(False, f"Console {origin()}/console/: {type(e).__name__}: {str(e)[:300]}\n"
                               f"      DNS: console.{env('OCE_DOMAIN')} and *.agents.{env('OCE_DOMAIN')} must point to {to}; then `CMD=check`")  # fmt: skip
    return tell(page == 200 and status == 200, f"Console: {page} {origin()}/console/, signed in, sees {len(names)} namespaces, signed out")  # fmt: skip
