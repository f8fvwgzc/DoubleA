"""What OpenClaw Enterprise needs in the cluster and its chart does not bring: Envoy Gateway (with the Gateway API),
cert-manager, a GatewayClass, and the HTTPS entry of the Console."""

import json
import re
import time
from ipaddress import ip_address, ip_network

from kube import Kube, Stop, env, say
from memory import OCE

ENVOY_GATEWAY = "1.9.5"  # 1.8.5 / 1.9.2 or newer: older ones have GHSA-gmx8-fhfh-mgjx
CERT_MANAGER = "v1.21.4"
EDGE = "oce-public"
ENVOY, CERTS = "envoy-gateway-system", "cert-manager"  # their usual namespaces
LABELS = {ENVOY: "control-plane=envoy-gateway", CERTS: "app.kubernetes.io/name=cert-manager,app.kubernetes.io/component=controller"}  # fmt: skip


def first_look(kube: Kube) -> None:
    """Before anything is changed: what this cluster cannot do."""
    ip = json.loads(kube.ctl("get", "svc", "kubernetes", "-n", "default", "-o", "json"))["spec"]["clusterIP"]
    if ":" in ip:
        raise Stop("this cluster gives IPv6 addresses first: OpenClaw Enterprise and oce-svc need IPv4")


def install(kube: Kube) -> None:
    """Only what is missing. A cluster that has its own keeps it."""
    skip = env("OCE_PLATFORM", "install") == "skip"
    charts = [("cert-manager", "certificates.cert-manager.io", CERTS, "cert-manager", "oci://quay.io/jetstack/charts/cert-manager",
               CERT_MANAGER, ["--set", "crds.enabled=true"]),
              ("Envoy Gateway", "envoyproxies.gateway.envoyproxy.io", ENVOY, "eg", "oci://docker.io/envoyproxy/gateway-helm",
               ENVOY_GATEWAY, [])]  # fmt: skip
    for name, crd, ns, release, ref, version, more in charts:
        state = kube.release(ns, release)  # a CRD alone says little: Helm makes it first
        if state == "deployed" or (state is None and kube.get("crd", crd)):
            say(f"  {name}: already there")
            continue
        if state and state.startswith("pending"):
            raise Stop(f"the Helm release {ns}/{release} is '{state}'. When no other Helm is at work on it:\n"
                       f"  helm --kube-context {kube.context} uninstall {release} -n {ns}\nthen run this again")  # fmt: skip
        if skip:
            raise Stop(f"{name} is not in the cluster and OCE_PLATFORM=skip")
        say(f"  {name} {version}: installing")
        kube.helm("upgrade", "--install", release, ref, "--version", version, "-n", ns,
                  "--create-namespace", "--wait", "--timeout", "10m", *more)  # fmt: skip
    for name, usual in (("cert-manager", CERTS), ("Envoy Gateway", ENVOY)):
        if not controllers(kube, usual):
            raise Stop(f"the CRDs of {name} are in the cluster, but no controller of it (a Deployment with {LABELS[usual]})")  # fmt: skip
    issuer = env("OCE_TLS_ISSUER")
    if issuer and env("OCE_EDGE", "gateway") == "gateway" and not kube.get("clusterissuer", issuer):
        raise Stop(f"cert-manager is there, but no ClusterIssuer '{issuer}' (OCE_TLS_ISSUER): make it, with a DNS-01 solver "
                   "for the wildcard name, then run this again")  # fmt: skip
    if not kube.get("gatewayclass", "eg"):
        kube.apply({"apiVersion": "gateway.networking.k8s.io/v1", "kind": "GatewayClass", "metadata": {"name": "eg"},
                    "spec": {"controllerName": "gateway.envoyproxy.io/gatewayclass-controller"}})  # fmt: skip
    kube.ctl("wait", "gatewayclass/eg", "--for=condition=Accepted", "--timeout=180s")


def controllers(kube: Kube, usual: str) -> list[str]:
    rows = (kube.get("deploy", "-A", "-l", LABELS[usual]) or {}).get("items", [])
    return sorted({d["metadata"]["namespace"] for d in rows})


def home(kube: Kube, usual: str) -> str:
    """The namespace where Envoy Gateway or cert-manager runs: a cluster's own one may have another."""
    found = controllers(kube, usual)
    return usual if usual in found or not found else found[0]


def edge(kube: Kube, domain: str, issuer: str) -> None:
    """https://console.<domain> and *.agents.<domain> → the OCE API. OCE_EDGE=none: your own Ingress does it."""
    hosts = [f"console.{domain}", f"*.agents.{domain}"]
    objects, own_ca = [], not issuer
    if own_ca:  # an own CA: browsers must be told to trust it (`ca` writes it to a file)
        issuer = EDGE
        objects = [
            {"apiVersion": "cert-manager.io/v1", "kind": "ClusterIssuer", "metadata": {"name": "oce-self-signed"},
             "spec": {"selfSigned": {}}},
            {"apiVersion": "cert-manager.io/v1", "kind": "Certificate", "metadata": {"name": "oce-public-ca", "namespace": home(kube, CERTS)},
             "spec": {"isCA": True, "commonName": "OCE Console CA", "secretName": "oce-public-ca", "duration": "87600h",
                      "privateKey": {"algorithm": "ECDSA", "size": 256}, "issuerRef": {"kind": "ClusterIssuer", "name": "oce-self-signed"}}},
            {"apiVersion": "cert-manager.io/v1", "kind": "ClusterIssuer", "metadata": {"name": EDGE},
             "spec": {"ca": {"secretName": "oce-public-ca"}}},
        ]  # fmt: skip
    objects += [
        {"apiVersion": "cert-manager.io/v1", "kind": "Certificate", "metadata": {"name": EDGE, "namespace": OCE},
         "spec": {"secretName": "oce-public-tls", "dnsNames": hosts, "issuerRef": {"kind": "ClusterIssuer", "name": issuer}}},
        {"apiVersion": "gateway.networking.k8s.io/v1", "kind": "Gateway", "metadata": {"name": EDGE, "namespace": OCE},
         "spec": {"gatewayClassName": "eg", "listeners": [
             {"name": f"https-{i}", "protocol": "HTTPS", "port": 443, "hostname": h, "allowedRoutes": {"namespaces": {"from": "Same"}},
              "tls": {"mode": "Terminate", "certificateRefs": [{"name": "oce-public-tls"}]}} for i, h in enumerate(hosts)]}},
        {"apiVersion": "gateway.networking.k8s.io/v1", "kind": "HTTPRoute", "metadata": {"name": EDGE, "namespace": OCE},
         "spec": {"parentRefs": [{"name": EDGE}], "hostnames": hosts,
                  "rules": [{"backendRefs": [{"name": "openclaw-enterprise-api", "port": 8080}], "timeouts": {"request": "0s"}}]}},
        # the API answers a path with %2F itself (docs/guides/deploy/kubernetes.md of OCE)
        {"apiVersion": "gateway.envoyproxy.io/v1alpha1", "kind": "ClientTrafficPolicy", "metadata": {"name": EDGE, "namespace": OCE},
         "spec": {"targetRefs": [{"group": "gateway.networking.k8s.io", "kind": "Gateway", "name": EDGE}],
                  "path": {"escapedSlashesAction": "KeepUnchanged"}}},
    ]  # fmt: skip
    kube.apply(*objects)
    end = time.monotonic() + 300
    while not (to := entry(kube)) and time.monotonic() < end:
        time.sleep(3)
    if not to:
        raise Stop(f"the gateway {OCE}/{EDGE} gets no address: Services of type LoadBalancer need one here (a cloud, MetalLB, …), or use OCE_EDGE=none")  # fmt: skip
    say(f"  DNS: console.{domain} and *.agents.{domain} must point to {', '.join(to)}")
    if own_ca:
        certificates(kube)
    until(kube, "certificate", OCE, EDGE, "Ready", 600)
    until(kube, "gateway", OCE, EDGE, "Programmed", 300)


def until(kube: Kube, what: str, ns: str, name: str, condition: str, wait_s: int) -> None:
    """It is so for what was applied last, not for what was there before."""
    end = time.monotonic() + wait_s
    while True:
        it = kube.get(what, name, "-n", ns) or {}
        found = it.get("status", {}).get("conditions", [])
        now = it.get("metadata", {}).get("generation", 0)
        if any(c["type"] == condition and c["status"] == "True" and c.get("observedGeneration", now) >= now for c in found):  # fmt: skip
            return
        if time.monotonic() > end:
            why = "; ".join(f"{c['type']}: {c.get('message', '')}" for c in found if c["status"] != "True")
            raise Stop(f"the {what} {ns}/{name} is not ready after {wait_s} s: {why}")
        time.sleep(2)


def certificates(kube: Kube) -> None:
    """cert-manager does not sign the Console's certificate again when only the CA behind it is another one."""
    certs, tls = home(kube, CERTS), "oce-public-tls"
    until(kube, "certificate", certs, "oce-public-ca", "Ready", 300)
    until(kube, "certificate", OCE, EDGE, "Ready", 600)
    ca = kube.secret(certs, "oce-public-ca").get("ca.crt")
    if kube.secret(OCE, tls).get("ca.crt") == ca:
        return
    say("  certificate: signed again, the CA behind it is a new one. Trust it: `CMD=ca`")
    kube.ctl("delete", "secret", tls, "-n", OCE)
    end = time.monotonic() + 300
    while kube.secret(OCE, tls).get("ca.crt") != ca:
        if time.monotonic() > end:
            raise Stop(
                f"the certificate {OCE}/{EDGE} was not signed again: see `kubectl describe certificate -n {OCE}`"
            )
        time.sleep(2)


def entry(kube: Kube) -> list[str]:
    """The addresses that the two DNS names must point to."""
    return [
        a["value"]
        for a in (kube.get("gateway", EDGE, "-n", OCE) or {}).get("status", {}).get("addresses", [])
    ]


def pod_cidrs(kube: Kube) -> list[str]:
    """The range of ALL Pods, also of nodes that come later: OCE trusts its proxies by address."""
    if given := env("OCE_POD_CIDRS"):
        return [c.strip() for c in given.split(",") if c.strip()]
    nodes = json.loads(kube.ctl("get", "nodes", "-o", "json"))["items"]
    blocks = sorted({c for n in nodes for c in n["spec"].get("podCIDRs") or [] if ":" not in c})
    conf = ((kube.get("configmap", "kubeadm-config", "-n", "kube-system") or {}).get("data") or {}).get("ClusterConfiguration", "")  # fmt: skip
    subnet = re.search(r"podSubnet:\s*([0-9.]+/[0-9]+)", conf)
    k3s = all(re.search(r"\+(k3s|rke2)", n["status"]["nodeInfo"]["kubeletVersion"]) for n in nodes)
    whole = subnet.group(1) if subnet else "10.42.0.0/16" if k3s else ""
    if whole:
        pods = (kube.get("pods", "-n", "kube-system") or {}).get("items", [])
        seen = [
            p["status"]["podIP"]
            for p in pods
            if p["status"].get("podIP") and not p["spec"].get("hostNetwork")
        ]
        net = ip_network(whole)
        if all(ip_address(a) in net for a in seen) and all(ip_network(b).subnet_of(net) for b in blocks):
            return [whole]
    raise Stop("set OCE_POD_CIDRS to the range of all Pods of this cluster, e.g. 10.244.0.0/16 (as your network plugin or cloud shows it)"
               + (f"; the nodes of now have {', '.join(blocks)}" if blocks else ""))  # fmt: skip


def dns_address(kube: Kube) -> str:
    """Of the DNS Service: a cache on each node answers at this address too. RKE2 gives the Service another name."""
    found = (kube.get("svc", "-n", "kube-system", "-l", "k8s-app=kube-dns") or {}).get("items", [])
    found = [s for s in found if any(p["port"] == 53 for p in s["spec"].get("ports", [])) and s["spec"].get("clusterIP") not in (None, "None")]  # fmt: skip
    if not found:
        raise Stop("there is no DNS Service with the label k8s-app=kube-dns in kube-system: OpenClaw Enterprise finds its DNS by that label")  # fmt: skip
    return min(found, key=lambda s: s["metadata"]["name"] != "kube-dns")["spec"]["clusterIP"]


def api_servers(kube: Kube) -> tuple[list[str], int]:
    """The addresses behind the Service `kubernetes`, and their port. Most network plugins look at a call after its
    address was translated to one of these."""
    slices = json.loads(kube.ctl("get", "endpointslices", "-n", "default", "-l", "kubernetes.io/service-name=kubernetes", "-o", "json"))["items"]  # fmt: skip
    hosts = sorted({a for s in slices for e in s["endpoints"] for a in e["addresses"] if ":" not in a})
    return hosts, slices[0]["ports"][0]["port"]


def inside(kube: Kube, pods: list[str]) -> list[str]:
    """Addresses of this cluster that are not in a private range, so that a sandbox with internet cannot reach them."""
    nodes = json.loads(kube.ctl("get", "nodes", "-o", "json"))["items"]
    own = [f"{a['address']}/32" for n in nodes for a in n["status"].get("addresses", [])
           if a["type"] in ("InternalIP", "ExternalIP") and ":" not in a["address"]]  # fmt: skip
    own += [f"{a}/32" for a in api_servers(kube)[0]]
    asked = [c.strip() for c in env("OCE_SANDBOX_DENY_CIDRS").split(",") if c.strip()]
    return sorted({str(n) for c in [*pods, *own, *asked] if (n := ip_network(c, strict=False)).is_global or c in asked})  # fmt: skip
