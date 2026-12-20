"""The databases: the bundled Postgres and Redis (namespace oce-data), or your own (OCE_DATA=external)."""

import json
import secrets
from pathlib import Path
from urllib.parse import urlsplit

import cluster
from kube import ROOT, Kube, Stop, env, need, say, warn
from memory import OCE

SVC, DATA = "oce-svc", "oce-data"
MANIFESTS = ROOT / "services/oce-svc/manifests"
CA = "/etc/openclaw/database-ca/ca.pem"  # where OCE's chart mounts it
OWN = "your own Postgres 17+ and Redis (OCE_DATA=external), see #your-own-databases"


def bundled() -> bool:
    return env("OCE_DATA", "bundled") == "bundled"


def make(kube: Kube) -> dict[str, str]:
    """OCE_DATABASE_URL and OCE_REDIS_URL for oce-svc; OCE's two go into its own Secret."""
    if not bundled():
        return _external(kube)
    kube.ctl("apply", "-f", str(MANIFESTS / "data/namespace.yaml"))
    names = ("POSTGRES_PASSWORD", "OCE_DB_PASSWORD", "OCC_APP_PASSWORD", "OCC_MIGRATOR_PASSWORD")
    pg = kube.keep_secret(DATA, "oce-postgres", {n: secrets.token_hex(24) for n in names})
    redis = kube.keep_secret(DATA, "oce-redis", {"password": secrets.token_hex(24)})
    host = f"oce-postgres.{DATA}.svc:5432"
    kube.put_secret(OCE, "occ-database", {"application-url": f"postgresql://occ_app:{pg['OCC_APP_PASSWORD']}@{host}/occ",
                                          "migration-url": f"postgresql://occ_migrator:{pg['OCC_MIGRATOR_PASSWORD']}@{host}/occ"})  # fmt: skip
    kube.ctl("apply", "-k", str(MANIFESTS / "data"))
    for name in ("oce-postgres", "oce-redis"):
        kube.rollout(DATA, f"statefulset/{name}")
    return {"OCE_DATABASE_URL": f"postgresql+asyncpg://oce:{pg['OCE_DB_PASSWORD']}@{host}/oce",
            "OCE_REDIS_URL": f"redis://:{redis['password']}@oce-redis.{DATA}.svc:6379/0"}  # fmt: skip


def _external(kube: Kube) -> dict[str, str]:
    """What is given wins; what is not given stays as it is in the cluster."""
    occ, svc = kube.secret(OCE, "occ-database"), kube.secret(SVC, "oce-svc")
    urls = {"application-url": env("OCC_APPLICATION_URL") or occ.get("application-url") or need("OCC_APPLICATION_URL", OWN),
            "migration-url": env("OCC_MIGRATION_URL") or occ.get("migration-url") or need("OCC_MIGRATION_URL", OWN)}  # fmt: skip
    if file := env("OCE_DATABASE_CA_FILE"):
        pem = Path(file).read_text()
        kube.put_secret(OCE, "occ-database-ca", {"ca.pem": pem})
        kube.put_secret(SVC, "oce-database-ca", {"ca.pem": pem})
    kube.put_secret(OCE, "occ-database", urls)
    return {n: env(n) or svc.get(n) or need(n, OWN) for n in ("OCE_DATABASE_URL", "OCE_REDIS_URL")}


def own_ca(kube: Kube) -> bool:
    return not bundled() and kube.get("secret", "occ-database-ca", "-n", OCE) is not None


def addresses(kube: Kube) -> list[str]:
    """The /32s that OCE's first start may reach."""
    if bundled():
        ip = json.loads(kube.ctl("get", "svc", "oce-postgres", "-n", DATA, "-o", "json"))["spec"]["clusterIP"]
        return [f"{ip}/32"]
    return [
        c.strip()
        for c in need("OCC_DATABASE_CIDRS", "the database's IPv4 addresses, each with /32").split(",")
    ]


def port(kube: Kube) -> int:
    """OCE's chart opens one port to the database."""
    if bundled():
        return 5432
    urls = kube.secret(OCE, "occ-database")
    try:
        found = {urlsplit(urls[n]).port or 5432 for n in ("application-url", "migration-url")}
    except ValueError:
        raise Stop("OCC_APPLICATION_URL or OCC_MIGRATION_URL is not a valid URL: a special character in the password must be written as %XX") from None  # fmt: skip
    if len(found) > 1:
        raise Stop("OCC_APPLICATION_URL and OCC_MIGRATION_URL must have the same port")
    return found.pop()


WRONG = """
SELECT 'Postgres 17 or newer is needed, this is ' || current_setting('server_version') WHERE current_setting('server_version_num')::int < 170000
UNION ALL SELECT 'there is no role occ_app' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'occ_app')
UNION ALL SELECT 'schema ' || n || ' is missing, or ' || current_user || ' may not create in it' FROM unnest(ARRAY['occ', 'drizzle']) n
  WHERE NOT coalesce(has_schema_privilege(to_regnamespace(n)::oid, 'CREATE'), false)
UNION ALL SELECT current_user || ' needs CREATE on the database' WHERE NOT has_database_privilege(current_database(), 'CREATE')
"""


# With the client of OCE's own image: psql is content with settings that this one refuses (TLS)
LOOK = r"""
const fs = require("fs"), dir = "/app/node_modules/.pnpm/";
const name = fs.existsSync(dir) && fs.readdirSync(dir).find(n => /^pg@/.test(n));
if (!name) { console.log("SKIP"); process.exit(0); }
const { Client } = require(dir + name + "/node_modules/pg");
const wait = s => new Promise(r => setTimeout(r, s * 1000));
async function ask(which, sql) {
  for (let i = 1; ; i++) {
    const c = new Client({ connectionString: process.env[which], connectionTimeoutMillis: 8000 });
    c.on("error", () => {});
    try { await c.connect(); return (await c.query(sql)).rows.map(r => Object.values(r)[0]); }
    catch (e) { if (i === 4) throw new Error(which + ": " + (e.message || e.code)); await wait(3); }
    finally { c.end().catch(() => {}); }
  }
}
(async () => {
  await wait(5);  // until the network plugin has seen this Pod
  for (const line of await ask("OCC_MIGRATION_URL", process.env.WRONG)) console.log("WRONG " + line);
  for (const line of await ask("OCC_APPLICATION_URL", "SELECT current_user"))
    if (line !== "occ_app") console.log("WRONG OCC_APPLICATION_URL must sign in as occ_app, not " + line);
})().catch(e => console.log("WRONG " + e.message)).finally(() => process.exit(0));
"""


def ready(kube: Kube, image: str, databases: list[str]) -> None:
    """Before OCE's first start, which must not fail half way: from a Pod with the same image and the same way out, can
    both roles do what its migrations need?"""
    if bundled():
        return
    name, labels = "oce-database-check", {"oce-svc/check": "database"}
    source = lambda key: {"secretKeyRef": {"name": "occ-database", "key": key}}  # noqa: E731
    spec = {"securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": "look", "image": image, "command": ["node", "-e", LOOK],
                            "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
                            "env": [{"name": "OCC_MIGRATION_URL", "valueFrom": source("migration-url")},
                                    {"name": "OCC_APPLICATION_URL", "valueFrom": source("application-url")}, {"name": "WRONG", "value": WRONG}]}]}  # fmt: skip
    if own_ca(kube):
        spec["containers"][0]["volumeMounts"] = [{"name": "ca", "mountPath": str(Path(CA).parent)}]
        spec["volumes"] = [{"name": "ca", "secret": {"secretName": "occ-database-ca"}}]
    dns = [{"ipBlock": {"cidr": f"{cluster.dns_address(kube)}/32"}},
           {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}}, "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}]  # fmt: skip
    kube.apply({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": name, "namespace": OCE},
                "spec": {"podSelector": {"matchLabels": labels}, "policyTypes": ["Egress"], "egress": [
                    {"to": dns, "ports": [{"protocol": p, "port": 53} for p in ("UDP", "TCP")]},
                    {"to": [{"ipBlock": {"cidr": c}} for c in databases], "ports": [{"protocol": "TCP", "port": port(kube)}]}]}})  # fmt: skip
    try:
        fine, log = kube.once(OCE, name, spec, labels, wait_s=900)  # it pulls OCE's image
    finally:
        kube.ctl("delete", "netpol", name, "-n", OCE, "--ignore-not-found")
    wrong = [line.removeprefix("WRONG ") for line in log.splitlines() if line.startswith("WRONG ")]
    if not fine or wrong:
        raise Stop("the database of OpenClaw Enterprise is not ready for its first start:\n  " + ("\n  ".join(wrong) or log) +
                   f"\nIt connects to {', '.join(databases)} (OCC_DATABASE_CIDRS), port {port(kube)} only, and with TLS only when the address says "
                   f"sslmode=verify-full. How to prepare {OWN}")  # fmt: skip
    if "SKIP" in log:
        return warn(
            "OpenClaw Enterprise's image has changed: its database could not be checked before its first start"
        )
    say("  your database: reachable, with the roles and schemas that are needed")


def backup(kube: Kube, running: str, touched: bool) -> None:
    """Before OCE's migrations to another release: they cannot be undone. `running` is the release that the database
    belongs to; `touched`: a try before this one may have changed it, so the dump from before that try stays.
    """
    if not bundled():
        if env("OCE_BACKUP_DONE").lower() != "yes":
            raise Stop("this changes the database of OpenClaw Enterprise and cannot be undone: make a backup, then run again with OCE_BACKUP_DONE=yes")  # fmt: skip
        return
    folder, good = "/var/lib/postgresql/backup", f"occ-of-{running[:12]}.dump"
    into = f"if [ -f {good} ]; then mv new {good}.later; else mv new {good}; fi" if touched else f"mv new {good}; rm -f {good}.later"  # fmt: skip
    script = (f"set -e; mkdir -p {folder}; cd {folder}; pg_dump -U postgres -Fc -f new occ; {into}; "
              f"find . -name 'occ-*' ! -name '{good}*' -delete")  # fmt: skip
    kube.ctl("exec", "-n", DATA, "statefulset/oce-postgres", "--", "sh", "-c", script)
    say(f"  backup of OpenClaw Enterprise's database: {DATA}/oce-postgres-0:{folder}/{good}" +
        (", from before the first try; as it is now: the same with .later" if touched else ""))  # fmt: skip
