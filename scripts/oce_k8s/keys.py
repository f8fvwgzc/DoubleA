"""oce-svc's service key for the API of OpenClaw Enterprise: made for a year, renewed in its last 60 days."""

import datetime as dt
import json

from console import signed_in
from control_plane import API
from database import SVC
from kube import Kube, Stop, say, warn
from memory import OCE, remembered

KEY_DAYS, RENEW_DAYS = 365, 60
CALL = """
import { networkInterfaces } from 'node:os';
let raw = ''; for await (const c of process.stdin) raw += c;
const { method, path, key, body } = JSON.parse(raw);
const ip = Object.values(networkInterfaces()).flat().find(a => a.family === 'IPv4' && !a.internal).address;
const r = await fetch(`http://${ip}:8080${path}`, { method, body: body ? JSON.stringify(body) : undefined,
  headers: { 'x-api-key': key, ...(body ? { 'content-type': 'application/json' } : {}) } });
console.log(JSON.stringify([r.status, await r.json().catch(() => ({}))]));
"""


def call(kube: Kube, method: str, path: str, key: str, body: dict | None = None) -> tuple[int, dict]:
    """The OCE API from inside its own Pod: it listens on the Pod's address only, where a port-forward cannot reach."""
    out = kube.ctl("exec", "-i", "-n", OCE, f"deploy/{API}", "--", "node", "--input-type=module", "-e", CALL,
                   stdin=json.dumps({"method": method, "path": path, "key": key, "body": body}))  # fmt: skip
    status, got = json.loads(out.strip().splitlines()[-1])
    return status, got


def service_key(kube: Kube) -> None:
    """The first start's key ends after 30 days; OCE has no call that extends one."""
    have = kube.get("secret", "oce-svc-occ", "-n", SVC)
    ends = ((have or {}).get("metadata", {}).get("annotations") or {}).get("oce-svc/expires-at", "")
    current = kube.secret(SVC, "oce-svc-occ").get("OCC_API_KEY") or ""
    if current and call(kube, "GET", "/installation", current)[0] == 200 and not _soon(ends):
        say(f"  service key: good until {ends[:10] or '?'}")
        return
    first = kube.secret(OCE, "occ-bootstrap-credentials").get("admin-service-key", "")
    key = next((k for k in (current, first) if k and call(kube, "GET", "/installation", k)[0] == 200), "")
    if not (who := remembered(kube).get("servicePrincipalId")):
        if not key:
            raise Stop("OCE refuses both saved service keys, and whose they were is not known: services/oce-svc/docs/OCE-API.md#service-key")  # fmt: skip
        warn("the first start's log is gone, so no one-year key can be made; the 30-day key is used")
        kube.put_secret(SVC, "oce-svc-occ", {"OCC_API_KEY": key})
        return
    body = {"servicePrincipalId": who, "name": "oce-svc", "expiresIn": KEY_DAYS * 86400}
    if key:
        status, got = call(kube, "POST", "/api/auth/service-keys", key, body)
    else:  # both ended: the administrator may make one too
        say("  service key: the saved ones have ended, making one as the administrator")
        with signed_in(kube) as web:
            status, got = web("POST", "/api/auth/service-keys", body)
    if status != 201:
        raise Stop(f"OCE made no service key: {status} {(got.get('error') or {}).get('message', '')}")
    data = got["data"]
    kube.put_secret(SVC, "oce-svc-occ", {"OCC_API_KEY": data["key"], "SERVICE_KEY_ID": data["id"]},
                    {"oce-svc/expires-at": data["expiresAt"]})  # fmt: skip
    say(f"  service key: new, good until {data['expiresAt'][:10]}")


def _soon(ends: str) -> bool:
    if not ends:
        return True
    left = dt.datetime.fromisoformat(ends.replace("Z", "+00:00")) - dt.datetime.now(dt.UTC)
    return left < dt.timedelta(days=RENEW_DAYS)
