"""oce-svc: its Secret, and the settings of this installation on top of services/oce-svc/manifests."""

import base64
import json
import os
import re
import secrets
import tempfile
from hashlib import sha256
from pathlib import Path

import cluster
from console import origin
from database import CA, MANIFESTS, SVC, bundled
from kube import Kube, Stop, env, need, say, warn
from memory import SETTINGS

VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def bootstrap_file() -> Path:
    return Path(env("OCE_BOOTSTRAP", str(MANIFESTS / "base/bootstrap.yaml"))).resolve()


def bootstrap(kube: Kube) -> str:
    """The bootstrap file's text. Not named: the one in the cluster, else the example."""
    if not env("OCE_BOOTSTRAP") and (live := kube.get("deploy", "oce-svc", "-n", SVC)):
        for v in live["spec"]["template"]["spec"]["volumes"]:
            if v["name"] == "bootstrap" and (
                there := kube.get("configmap", v["configMap"]["name"], "-n", SVC)
            ):
                return there["data"]["bootstrap.yaml"]
    return bootstrap_file().read_text()


def replicas() -> int:
    if not (n := env("OCE_SVC_REPLICAS", "1")).isdecimal() or not int(n):
        raise Stop(f"OCE_SVC_REPLICAS is '{n}': a number from 1")
    return int(n)


def image() -> dict[str, str]:
    ref = env("OCE_SVC_IMAGE", "doublea/oce-svc:r91")
    name, at, digest = ref.partition("@")
    if at:
        return {"newName": name if ":" not in name.rpartition("/")[2] else name.rpartition(":")[0], "digest": digest}  # fmt: skip
    name, colon, tag = ref.rpartition(":")
    if not colon or "/" in tag:
        raise Stop(f"OCE_SVC_IMAGE is '{ref}': it needs a tag or a digest")
    return {"newName": name, "newTag": tag}


def _bytes(size: str) -> float:
    number, unit = re.fullmatch(r"([0-9.]+)([A-Za-z]*)", size).groups()
    return float(number) * {"": 1, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "M": 1e6, "G": 1e9, "T": 1e12}[unit]


def claim(kube: Kube) -> dict:
    """The claim of the checkouts. Kubernetes lets it grow; its class and access mode are fixed once it is made."""
    many, cls, size = replicas() > 1, env("OCE_RUNS_STORAGE_CLASS"), env("OCE_RUNS_SIZE", "20Gi")
    if not re.fullmatch(r"[0-9]+(Mi|Gi|Ti)", size):
        raise Stop(f"OCE_RUNS_SIZE is '{size}': e.g. 50Gi")
    live = (kube.get("pvc", "oce-runs", "-n", SVC) or {}).get("spec") or {}
    if live:
        modes, has = live["accessModes"], live.get("storageClassName", "")
        if (many and "ReadWriteMany" not in modes) or (cls and cls != has):
            raise Stop(f"the checkouts are on a volume of class '{has}', {modes[0]}, and Kubernetes cannot change that. To move: wait until no task runs, then\n"
                       f"  kubectl --context {kube.context} -n {SVC} scale deploy/oce-svc --replicas=0\n"
                       f"  kubectl --context {kube.context} -n {SVC} delete pvc oce-runs   (the checkouts of unfinished tasks are lost)\nand run this again")  # fmt: skip
        there = live["resources"]["requests"]["storage"]
        return {"accessModes": modes, "storageClassName": has, "resources": {"requests": {"storage": max(there, size, key=_bytes)}}}  # fmt: skip
    if many:
        need("OCE_RUNS_STORAGE_CLASS", "a class with ReadWriteMany (NFS, EFS, Filestore, CephFS), for OCE_SVC_REPLICAS above 1")  # fmt: skip
    return {"accessModes": ["ReadWriteMany" if many else "ReadWriteOnce"], "resources": {"requests": {"storage": size}}} | (
        {"storageClassName": cls} if cls else {})  # fmt: skip


def first_look(kube: Kube) -> None:
    """Before anything is changed: what would make oce-svc's own part fail at the very end."""
    if not bootstrap_file().is_file():
        raise Stop(f"OCE_BOOTSTRAP: there is no file {bootstrap_file()}")
    image(), claim(kube)
    for name in sorted({env("OCE_SVC_PULL_SECRET"), env("SANDBOX_PULL_SECRET")} - {""}):
        if not kube.get("secret", name, "-n", SVC):
            k = f"  kubectl --context {kube.context}"
            raise Stop(f"there is no Secret {SVC}/{name} for your registry:\n{k} create namespace {SVC}\n"
                       f"{k} create secret docker-registry {name} -n {SVC} --docker-server=… --docker-username=… --docker-password=…")  # fmt: skip


def make_secrets(kube: Kube, urls: dict[str, str]) -> None:
    own = {"OCE_ADMIN_KEY": "oce_admin_" + secrets.token_urlsafe(32), "SERVICE_RPC_TOKEN": secrets.token_urlsafe(32),
           "OCE_SECRETS_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()}  # fmt: skip
    have = kube.keep_secret(SVC, "oce-svc", own | urls)
    # what the bootstrap file names as ${NAME}, and other secrets, when they are in this shell's environment
    text = bootstrap(kube)
    if not env("OCE_BOOTSTRAP") and text != bootstrap_file().read_text():
        say("  bootstrap file: as in the cluster (OCE_BOOTSTRAP names another one)")
    named = set(VAR.findall(text))
    given = {n: v for n in {*named, "OPENAI_API_KEY", "AUTHZ_TOKEN"} if (v := os.environ.get(n, "").strip())}
    if changed := {n: v for n, v in (given | urls).items() if have.get(n) != v}:
        kube.put_secret(SVC, "oce-svc", have | changed)
        say(f"  Secret {SVC}/oce-svc: set {', '.join(sorted(changed))}")
    for n in sorted(named - given.keys() - have.keys()):
        warn(f"{n} is named in the bootstrap file and not set: what needs it is not set up until you run this again with it")  # fmt: skip


def stamp(kube: Kube) -> dict[str, str]:
    """In the Pod's annotations, so that a changed Secret restarts it."""
    both = [kube.secret(SVC, "oce-svc"), kube.secret(SVC, "oce-svc-occ")]
    return {"oce-svc/secrets": sha256(json.dumps(both, sort_keys=True).encode()).hexdigest()[:16]}


def overlay(kube: Kube) -> str:
    """This installation's manifests as text (kustomize, nothing is written into the repository)."""
    literals = {"OCE_CONSOLE_URL": origin(), "SANDBOX_IMAGE": env("SANDBOX_IMAGE", "doublea-sandbox:0.177.4")}
    literals |= {k: v for k in SETTINGS if (v := env(k))}
    add = lambda path, value: {"op": "add", "path": path, "value": value}  # noqa: E731
    pod = "/spec/template/spec"
    deployment = [add("/spec/template/metadata/annotations", stamp(kube))]
    pull = [add(f"{pod}/imagePullSecrets", [{"name": s}])] if (s := env("OCE_SVC_PULL_SECRET")) else []
    deployment += pull
    if memory := env("OCE_SVC_MEMORY"):
        deployment.append(add(f"{pod}/containers/0/resources/limits/memory", memory))
    if kube.get("secret", "oce-database-ca", "-n", SVC) and not bundled():
        deployment.append(add(f"{pod}/volumes/-", {"name": "database-ca", "secret": {"secretName": "oce-database-ca"}}))  # fmt: skip
        for box in ("initContainers", "containers"):
            deployment += [add(f"{pod}/{box}/0/volumeMounts/-", {"name": "database-ca", "mountPath": str(Path(CA).parent), "readOnly": True}),
                           add(f"{pod}/{box}/0/env/-", {"name": "PGSSLROOTCERT", "value": CA})]  # fmt: skip
    pods = cluster.pod_cidrs(kube)
    internet = [add("/spec/egress/0/to/0/ipBlock/except/-", c) for c in cluster.inside(kube, pods)]
    dns = [
        f"{cluster.dns_address(kube)}/32",
        *(c.strip() for c in env("OCE_DNS_CIDRS").split(",") if c.strip()),
    ]
    internet += [add("/spec/egress/1/to/-", {"ipBlock": {"cidr": c}}) for c in dns]
    patches = [
        ("PersistentVolumeClaim", "oce-runs", [add("/spec", claim(kube))]),
        ("Deployment", "oce-svc", deployment),
        ("NetworkPolicy", "oce-sandbox-internet", internet),
    ] + ([("Deployment", "oce-tenants", pull)] if pull else [])
    with tempfile.TemporaryDirectory(dir=MANIFESTS, prefix=".render-") as tmp:
        here = Path(tmp)
        (here / "bootstrap.yaml").write_text(bootstrap(kube))
        (here / "kustomization.yaml").write_text(json.dumps({
            "apiVersion": "kustomize.config.k8s.io/v1beta1", "kind": "Kustomization", "resources": ["../base"],
            "components": ["../scale"] if replicas() > 1 else [],
            "configMapGenerator": [{"name": "oce-svc", "namespace": SVC, "behavior": "merge", "literals": [f"{k}={v}" for k, v in literals.items()]},
                                   {"name": "oce-svc-bootstrap", "namespace": SVC, "behavior": "replace", "files": ["bootstrap.yaml"]}],
            "images": [{"name": "doublea/oce-svc"} | image()], "replicas": [{"name": "oce-svc", "count": replicas()}],
            "patches": [{"target": {"kind": kind, "name": name}, "patch": json.dumps(ops)} for kind, name, ops in patches],
        }))  # fmt: skip
        return kube.ctl("kustomize", str(here))


def render(kube: Kube) -> str:
    return overlay(kube) + (f"---\n{kube.ctl('kustomize', str(MANIFESTS / 'data'))}" if bundled() else "")


def deploy(kube: Kube) -> None:
    kube.ctl("apply", "-f", "-", stdin=overlay(kube))
    if replicas() == 1:  # from a time with more: it would keep the node of the only one from being drained
        kube.ctl("delete", "pdb", "oce-svc", "-n", SVC, "--ignore-not-found")
    kube.rollout(SVC, "deploy/oce-svc")


def restart(kube: Kube) -> None:
    """With the Secrets as they are now, and nothing else changed."""
    note = {"spec": {"template": {"metadata": {"annotations": stamp(kube)}}}}
    kube.ctl("patch", "deploy/oce-svc", "-n", SVC, "--type=merge", "-p", json.dumps(note))
    kube.rollout(SVC, "deploy/oce-svc")
