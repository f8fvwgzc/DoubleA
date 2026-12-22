"""OpenClaw Enterprise and oce-svc on Kubernetes, ready to use: `make oce-k8s CMD=up` (services/oce-svc/docs/OCE-API.md#deploy).

up       install or repair everything; run it again after a change of a setting or of the bootstrap file
upgrade  the same with the OCE version of this checkout, or the newest images of OCE_CHANNEL
check    the API, the bootstrap file, the sandboxes' walls and the Console's sign-in
key      renew oce-svc's OCE service key when it ends within 60 days; needs KUBE_CONTEXT only
ca       write the Console's own CA certificate to ./oce-ca.crt (only without OCE_TLS_ISSUER)
render   print the manifests of this installation, for Git or Argo CD (no Secrets)
"""

import os
import re
import sys
from pathlib import Path

import checks
import cluster
import console
import control_plane
import database
import keys
import memory
import service
from kube import ROOT, Kube, Stop, env, need, say, warn


def value(text: str, where: str) -> str:
    """What stands after the `=`: quotes are taken off, a comment after it too."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        inner, end, rest = text[1:].partition(text[0])
        if not end or (rest.strip() and not rest.strip().startswith("#")):
            raise Stop(f"{where}: the quotes do not match")
        return inner
    return "" if text.startswith("#") else text.partition(" #")[0].strip()


def load(file: Path) -> list[str]:
    """KEY=value lines of OCE_K8S_FILE; what is already in the environment wins. → the names that the installer does not
    know: the bootstrap file must use them."""
    known = {
        n
        for f in Path(__file__).parent.glob("*.py")
        for n in re.findall(r'"([A-Z][A-Z0-9_]+)"', f.read_text())
    }
    names = []
    for i, line in enumerate(file.read_text().splitlines(), 1):
        name, eq, rest = line.strip().removeprefix("export ").partition("=")
        if eq and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value(rest, f"{file.name} line {i}"))
            names.append(name.strip())
    return [n for n in names if n not in known]


def unread(kube: Kube, names: list[str]) -> None:
    """A misspelled setting must not go unseen."""
    if names and service.bootstrap_file().is_file():
        named = service.VAR.findall(service.bootstrap(kube))
        for name in [n for n in names if n not in named]:
            warn(f"{env('OCE_K8S_FILE', 'oce-k8s.env')}: nothing reads {name}")


def up(kube: Kube, upgrade: bool) -> None:
    for ns in (memory.OCE, database.SVC, database.DATA):
        if (kube.get("namespace", ns) or {}).get("status", {}).get("phase") == "Terminating":
            raise Stop(f"the namespace {ns} is being deleted: run this again when it is gone")
    saved = memory.recall(kube, tell=True)
    domain = need("OCE_DOMAIN", "e.g. oce.example.com; the Console is console.<it>")
    need("OCE_ADMIN_EMAIL", "the Console's first administrator")
    say(f"{kube.context}: {domain}" + (" (installed)" if memory.installed(saved) else " (new)"))
    cluster.first_look(kube)
    service.first_look(kube)
    kube.apply({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": memory.OCE}})
    memory.keep_inputs(kube, saved)
    say("1/5 platform")
    cluster.install(kube)
    say("2/5 secrets and databases")
    kube.ctl("apply", "-f", str(database.MANIFESTS / "base/namespace.yaml"))
    service.make_secrets(kube, database.make(kube))
    say("3/5 OpenClaw Enterprise")
    control_plane.install(kube, upgrade)
    if env("OCE_EDGE", "gateway") == "gateway":
        cluster.edge(kube, domain, env("OCE_TLS_ISSUER"))
    keys.service_key(kube)
    say("4/5 oce-svc")
    service.deploy(kube)
    say("5/5 check")
    good = checks.check(kube)
    c = f"kubectl --context {kube.context}"
    say(f"\nConsole password:  {c} -n {memory.OCE} get secret occ-bootstrap-credentials -o jsonpath='{{.data.admin-password}}' | base64 -d\n"
        f"oce-svc admin key: {c} -n {database.SVC} get secret oce-svc -o jsonpath='{{.data.OCE_ADMIN_KEY}}' | base64 -d\n"
        f"API in the cluster: http://oce-svc.{database.SVC}.svc:8102/v1 (label your namespace: oce-svc/client=true)")  # fmt: skip
    if not good:
        raise SystemExit(1)


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "help"
    if command not in ("up", "upgrade", "check", "key", "ca", "render"):
        print(__doc__)
        return
    file = Path(env("OCE_K8S_FILE", str(ROOT / "oce-k8s.env")))
    names = load(file) if file.exists() else []
    kube = Kube(need("KUBE_CONTEXT", "the cluster, as `kubectl config get-contexts` names it"))
    unread(kube, names)
    if command in ("up", "upgrade"):
        return up(kube, command == "upgrade")
    if not memory.installed(memory.recall(kube)):
        raise Stop(f"nothing is installed in {kube.context} yet: run `up` first")
    if command == "check":
        raise SystemExit(0 if checks.check(kube) else 1)
    if command == "key":
        before = service.stamp(kube)
        keys.service_key(kube)
        if service.stamp(kube) != before:
            service.restart(kube)
    elif command == "ca":
        if not (ca := console.own_ca(kube)):
            raise Stop("no own CA: the certificate comes from OCE_TLS_ISSUER")
        Path("oce-ca.crt").write_text(ca)
        say("oce-ca.crt written: trust it in the browsers that open the Console")
    else:
        print(service.render(kube))


if __name__ == "__main__":
    main()
