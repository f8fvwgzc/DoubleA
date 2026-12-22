"""OpenClaw Enterprise itself: its Secrets, values and Installation file, and the Helm release."""

import contextlib
import hmac
import json
import secrets
import tempfile
import time
from pathlib import Path

import cluster
import database
import release
from cluster import EDGE
from console import origin
from database import DATA, SVC
from kube import Kube, Stop, env, need, say
from memory import OCE, installed, remember, remembered

RELEASE, API, WORKER = "oce", "openclaw-enterprise-api", "openclaw-enterprise-worker"


def make_secrets(kube: Kube) -> None:
    """Once. They are in the cluster only: nothing is printed or written to this computer."""
    kube.keep_secret(OCE, "occ-bootstrap-credentials", {"admin-password": secrets.token_urlsafe(32), "admin-service-key": f"occ_{secrets.token_urlsafe(32)}"})  # fmt: skip
    kube.keep_secret(OCE, "occ-auth", {"secret": secrets.token_hex(32)})
    kube.keep_secret(OCE, "occ-private-gateway-key", {"occ": secrets.token_hex(32)})


def network(kube: Kube) -> tuple[list[str], list[str], int]:
    """(database /32s, Kubernetes API /32s, its port), and the rules that the chart's own policies leave out."""
    vip = json.loads(kube.ctl("get", "svc", "kubernetes", "-n", "default", "-o", "json"))["spec"]["clusterIP"]
    hosts, port = cluster.api_servers(kube)
    rules = [{"to": [{"ipBlock": {"cidr": f"{cluster.dns_address(kube)}/32"}}], "ports": [{"protocol": p, "port": 53} for p in ("UDP", "TCP")]},
             {"to": [{"ipBlock": {"cidr": f"{vip}/32"}}], "ports": [{"protocol": "TCP", "port": 443}]}]  # fmt: skip
    if database.bundled():
        # the Service address is translated to the Pod's before most network plugins look: allow the Pod by its label
        rules.append({"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": DATA}},
                              "podSelector": {"matchLabels": {"app.kubernetes.io/name": "oce-postgres"}}}],
                      "ports": [{"protocol": "TCP", "port": 5432}]})  # fmt: skip
    kube.apply({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "oce-initialization", "namespace": OCE},
                "spec": {"podSelector": {"matchLabels": {"app.kubernetes.io/name": "openclaw-enterprise", "app.kubernetes.io/instance": RELEASE,
                                                         "app.kubernetes.io/component": "initialization"}},
                         "policyTypes": ["Egress"], "egress": rules}})  # fmt: skip
    return database.addresses(kube), [f"{h}/32" for h in hosts], port


def label(text: str) -> dict[str, str]:
    k, _, v = text.partition("=")
    return {k: v}


def installation(kube: Kube, images: dict[str, str], cidrs: list[str]) -> dict:
    """installation.yaml: what the control plane starts with (OCE deploy/examples/production/installation.yaml)."""
    storage = env("OCE_STORAGE_CLASS") or default_class(kube)
    inside = {"authentication": {"mode": "inCluster"}}
    return {
        "occ": {"cluster": env("OCE_CLUSTER_NAME", "oce")}, "backend": [], "presets": {"includeDefaults": True},
        "drivers": {
            "plugin": [{"id": "codex-plugin", "configuration": {"catalogSource": release.plugin_catalog(images["revision"])}}, {"id": "occ-plugin", "configuration": {}}],
            "configuration": {"id": "config-kubernetes", "configuration": inside},
            "iam": {"id": "native-iam", "configuration": {}},
            "secret": {"id": "secret-kubernetes", "configuration": inside},
            "token_service": {"id": "occ", "configuration": {}},
            "compute": {"id": "compute-kubernetes", "configuration": inside | {
                "images": {"gateway": images["runtime"], "agent": images["runtime"], "requireImmutableDigest": True},
                "resources": {
                    "gateway": {"requests": {"cpu": "100m", "memory": "2560Mi"}, "limits": {"cpu": "4", "memory": "4Gi"}},
                    "agent": {"requests": {"cpu": "100m", "memory": "768Mi"}, "limits": {"cpu": "4", "memory": "6Gi"}},
                    "namespace": {"quota": {"pods": env("OCE_PODS_PER_NAMESPACE", "20")},
                                  "containerDefaults": {"requests": {"cpu": "100m", "memory": "128Mi"}, "limits": {"cpu": "4", "memory": "2Gi"}}},
                },
                "network": {"dns": {"namespace": "kube-system", "podLabels": {"k8s-app": "kube-dns"}}, "gatewayPort": 8080,
                            "gatewayTrustedProxyCidrs": cidrs},
                "servicePrincipalCredentials": {"mode": "projectedServiceAccountToken", "audience": "openclaw-enterprise", "expirationSeconds": 900},
                "runtime": {"gatewayStorageClassName": storage, "nativeOpenClawSessionCapacity": 8,
                            "nodeSelector": label(env("OCE_AGENT_NODES", "kubernetes.io/os=linux")),
                            "gatewayNodeSelector": label(env("OCE_CONTROL_NODES", "kubernetes.io/os=linux")),
                            "transportSecretPrefix": "openclaw-agent-transport"}}},
        }}  # fmt: skip


def default_class(kube: Kube) -> str:
    for c in (kube.get("storageclass") or {}).get("items", []):
        notes = c["metadata"].get("annotations") or {}
        if notes.get("storageclass.kubernetes.io/is-default-class") == "true":
            return c["metadata"]["name"]
    raise Stop("the cluster has no default StorageClass: set OCE_STORAGE_CLASS")


def values(kube: Kube, images: dict[str, str], databases: list[str], api: list[str], port: int, cidrs: list[str]) -> dict:  # fmt: skip
    envoy = cluster.home(kube, cluster.ENVOY)
    clients = [{"namespace": SVC, "podLabels": {"app.kubernetes.io/name": "oce-svc"}}]
    if env("OCE_EDGE", "gateway") == "gateway":
        clients.append({"namespace": envoy, "podLabels": {"gateway.envoyproxy.io/owning-gateway-name": EDGE}})
        proxy = {"preset": "generic", "cidrs": cidrs, "clientAddressHeader": "x-forwarded-for"}
    else:  # e.g. OCE_INGRESS_PODS=ingress-nginx:app.kubernetes.io/name=ingress-nginx
        ns, _, pods = need("OCE_INGRESS_PODS", "<namespace>:<label>=<value> of your ingress controller's Pods").partition(":")  # fmt: skip
        clients.append({"namespace": ns, "podLabels": label(pods)})
        proxy = {"preset": env("OCE_INGRESS_PRESET", "ingress-nginx"), "cidrs": cidrs}
        if proxy["preset"] == "generic":
            proxy["clientAddressHeader"] = "x-forwarded-for"
        elif (
            proxy["preset"] != "ingress-nginx"
        ):  # OCE's `aws` is a load balancer without Pods: its chart opens the API to Pods only
            raise Stop(f"OCE_INGRESS_PRESET is '{proxy['preset']}': ingress-nginx or generic")
    return {
        "images": {"controller": images["controller"]},
        "installation": {"name": env("OCE_INSTALLATION_NAME", "openclaw-enterprise")},
        "auth": {"baseUrl": origin()},
        "agentNativeAdmin": {"enabled": True, "domain": f"agents.{env('OCE_DOMAIN')}"},
        "bootstrap": {"adminEmail": env("OCE_ADMIN_EMAIL"), "credentials": {"secretName": "occ-bootstrap-credentials"}},
        "database": {"cidrs": databases, "port": database.port(kube)} | ({"caSecretName": "occ-database-ca"} if database.own_ca(kube) else {}),
        "cluster": {"cidrs": api, "port": port}, "api": {"clients": clients, "trustedProxy": proxy},
        "gatewayRouting": {"enabled": True, "gatewayClassName": "eg", "envoyNamespace": envoy, "private": {"apiKeySecretName": "occ-private-gateway-key"}},
        "channelEgress": {"enabled": False}, "controlPlane": {"nodeSelector": label(env("OCE_CONTROL_NODES", "kubernetes.io/os=linux"))},
    }  # fmt: skip


def remember_principal(kube: Kube) -> None:
    """The id that new service keys need is only in the log of the first start, and an upgrade removes that log."""
    log = kube.ctl("logs", f"job/{RELEASE}-initialization", "-n", OCE, "-c", "bootstrap", check=False)
    for line in log.splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            if found := json.loads(line).get("servicePrincipalId"):
                return remember(kube, servicePrincipalId=found)


def may_continue(kube: Kube, state: str | None, done: bool) -> None:
    """Helm does not go on by itself after a run that was cut off, and OCE's first start works on an empty database only."""
    logs = f"  kubectl --context {kube.context} -n {OCE} logs job/{RELEASE}-initialization --all-containers"
    if state in (None, "deployed"):
        return
    if state == "failed" and done:
        return say("  OpenClaw Enterprise: the last change did not end well, trying again")
    if state.startswith("pending") and done:
        last = max(
            int(r["revision"]) for r in json.loads(kube.helm("history", RELEASE, "-n", OCE, "-o", "json"))
        )
        to = (
            last if initialization(kube)[1].get("succeeded") or last == 1 else last - 1
        )  # its migrations are done: stay with its images
        raise Stop(f"the Helm release {OCE}/{RELEASE} is '{state}': another run is at work, or one was cut off. If none is at work:\n"
                   f"  helm --kube-context {kube.context} rollback {RELEASE} {to} -n {OCE}\nthen run this again")  # fmt: skip
    raise Stop(f"OpenClaw Enterprise's first start did not end well (Helm release {OCE}/{RELEASE}: '{state}'). Why:\n{logs}\n"
               "It cannot be repeated on a database that is half made. Nothing of value is in it yet: remove it and start again, "
               "services/oce-svc/docs/OCE-API.md#remove-it")  # fmt: skip


def stop_writers(kube: Kube) -> None:
    """OCE's migrations need its API and worker to be away (its docs/guides/deploy/production-upgrade.md)."""
    kube.ctl("scale", f"deploy/{API}", f"deploy/{WORKER}", "--replicas=0", "-n", OCE)
    which = f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component in (api,worker)"
    end = time.monotonic() + 180
    while (kube.get("pods", "-n", OCE, "-l", which) or {}).get("items"):
        if time.monotonic() > end:
            raise Stop(f"the Pods of OpenClaw Enterprise do not stop:\n{kube.why(OCE)}")
        time.sleep(2)


def start_writers(kube: Kube) -> None:
    kube.ctl("scale", f"deploy/{API}", f"deploy/{WORKER}", "--replicas=1", "-n", OCE)


def initialization(kube: Kube) -> tuple[str, dict]:
    """(uid, status) of the Job of the first start or of the last change; ("", {}): there is none."""
    job = kube.get("job", f"{RELEASE}-initialization", "-n", OCE) or {}
    return job.get("metadata", {}).get("uid", ""), job.get("status") or {}


def migrated(kube: Kube, before: str) -> bool:
    """Has this run's initialization Job got as far as the database's migrations? `before` is the uid of the last one's:
    it stays when Helm refuses a chart before it starts anything."""
    uid, status = initialization(kube)
    if uid in ("", before):
        return False
    pods = (kube.get("pods", "-n", OCE, "-l", f"batch.kubernetes.io/controller-uid={uid}") or {}).get("items", [])  # fmt: skip
    boxes = [
        c for p in pods for c in p["status"].get("initContainerStatuses", []) if c["name"] == "migration"
    ]
    if not pods:  # nobody can say any more
        return bool(status.get("failed") or status.get("succeeded"))
    return any({"terminated", "running"} & (c["state"].keys() | c.get("lastState", {}).keys()) for c in boxes)


def install(kube: Kube, upgrade: bool) -> None:
    remember_principal(kube)
    saved, state = remembered(kube), kube.release(OCE, RELEASE)
    may_continue(kube, state, installed(saved))
    if saved.get("controller") and not upgrade:
        images = {k: saved[k] for k in ("channel", "revision", "controller", "runtime")}
        say(f"  images: {images['channel']} as installed (commit {images['revision'][:12]}; `upgrade` takes newer ones)")  # fmt: skip
    else:
        images = release.resolve(env("OCE_CHANNEL", release.TESTED))
        say(f"  images: {images['channel']} → commit {images['revision'][:12]}\n    {images['controller']}\n    {images['runtime']}")  # fmt: skip
    chart, cidrs = release.chart(images["revision"]), cluster.pod_cidrs(kube)
    remember(kube, OCE_POD_CIDRS=",".join(cidrs))
    make_secrets(kube)
    databases, api, port = network(kube)
    if not state:
        database.ready(kube, images["controller"], databases)
    startup = json.dumps(installation(kube, images, cidrs), indent=1)
    chosen = json.dumps(values(kube, images, databases, api, port, cidrs), sort_keys=True)
    # read at start only, like the Installation file; keyed, because a ConfigMap shows the result
    secret = [kube.secret(OCE, n) for n in ("occ-database", "occ-database-ca")]
    wanted = hmac.new(kube.secret(OCE, "occ-auth")["secret"].encode(), json.dumps([images["revision"], chosen, startup, secret]).encode(), "sha256").hexdigest()  # fmt: skip
    if state == "deployed" and saved.get("applied") == wanted:
        return say("  OpenClaw Enterprise: nothing to change")
    # `revision` is what was tried last, `running` what was the last to end well: its API and worker may be at work
    running = saved.get("running") or saved.get("revision") or ""
    moves = bool(state) and running not in ("", images["revision"])
    touched = bool(saved.get("touched"))  # a try before this one may have changed the database
    if moves:
        database.backup(kube, running, touched)
    # from here on this release is the one to go on with, also when this run is cut off
    remember(kube, applied="", running=running, started="yes" if installed(saved) else "", **images)
    kube.put_secret(OCE, "occ-installation-startup", {"installation.yaml": startup})
    say(f"  OpenClaw Enterprise: {'changing' if state else 'installing'} (pulls the images, a few minutes)")
    if moves:
        stop_writers(kube)
        remember(kube, touched="yes")
    job, _ = initialization(kube)
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "values.json"
        file.write_text(chosen)
        try:
            kube.helm("upgrade" if state else "install", RELEASE, str(chart), "-n", OCE, "-f", str(file), "--wait", "--timeout", "15m")  # fmt: skip
        except Stop as e:
            why, then = kube.why(OCE), ""
            check = f"job/{RELEASE}-initialization"  # OCE's own words on what it does not like
            why += kube.ctl("logs", check, "-n", OCE, "-c", "installation-check", "--tail=5", check=False)[
                :1500
            ]
            if moves and (touched or migrated(kube, job)):
                then = "\nIts API and worker stay stopped: the database may be changed already. Run this again when the reason is gone."
            elif moves:
                start_writers(kube)
                remember(kube, touched="")
                then = "\nThe database is unchanged and the version before runs again. Run this again when the reason is gone."  # fmt: skip
            raise Stop(f"{e}\n{why}{then}") from None
        finally:
            remember_principal(kube)
    if moves:
        start_writers(kube)
    for d in (API, WORKER):
        if state:
            kube.ctl("rollout", "restart", f"deploy/{d}", "-n", OCE)
        kube.rollout(OCE, f"deploy/{d}")
    remember(kube, applied=wanted, running=images["revision"], started="yes", touched="")
