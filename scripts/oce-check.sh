#!/usr/bin/env bash
# Check local OpenClaw Enterprise (R88): Console page over HTTPS (with OCE's own CA), admin password sign-in
# (session cookie, then sign-out), and the OCC API with the service key from .env. Prints only ok/fail lines:
# the password and keys are read inside python from their 0600 files and never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] && set -a && . ./.env && set +a
STATE=.data/oce/state
[[ -f "$STATE/state.json" ]] || { echo "OCE is not set up: run \`make oce-up\`" >&2; exit 1; }

python3 -I - "$STATE" "${OCC_URL:-http://127.0.0.1:${OCE_API_PORT:-3000}}" <<'PY'
import http.cookiejar, json, os, ssl, sys, urllib.error, urllib.request

state, api = sys.argv[1:3]
key = os.environ.get("OCC_API_KEY", "")  # from .env via the environment, never argv
origin = json.load(open(f"{state}/state.json")).get("browserOrigin") or ""
ctx = ssl.create_default_context(cafile=f"{state}/browser-ca.crt")
jar = http.cookiejar.CookieJar()
web = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(jar))
failed = 0

def check(name, fn):
    global failed
    try:
        print(f"ok    {name}: {fn()}")
    except urllib.error.HTTPError as e:
        failed += 1; print(f"FAIL  {name}: HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        failed += 1; print(f"FAIL  {name}: {type(e).__name__}: {str(e)[:160]}")

def call(opener, method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"accept": "application/json", **(headers or {})})
    if data is not None:
        req.add_header("content-type", "application/json")
    with opener.open(req, timeout=20) as r:
        return r.status, r.read()

check("Console page", lambda: f"{call(web, 'GET', origin + '/console/')[0]} {origin}/console/")

def sign_in():
    password = open(f"{state}/initial-admin-password").read().strip()
    h = {"origin": origin}
    status, _ = call(web, "POST", origin + "/api/auth/sign-in/email",
                     {"email": "admin@development.openclaw.invalid", "password": password}, h)
    del password
    _, body = call(web, "GET", origin + "/api/auth/session", headers=h)
    who = (json.loads(body or b"{}").get("user") or json.loads(body or b"{}").get("data", {}).get("user") or {})
    call(web, "POST", origin + "/api/auth/sign-out", {}, h)
    return f"{status}, session for {who.get('email', '?')}, signed out again"

check("Admin sign-in", sign_in)

def api_check():
    if not key:
        raise RuntimeError("OCC_API_KEY is not in .env: run `make oce-key`")
    status, body = call(urllib.request.build_opener(), "GET", api + "/installation", headers={"x-api-key": key})
    inst = json.loads(body or b"{}").get("data") or {}
    return f"{status} {api}/installation (installation {str(inst.get('id', '?'))[:12]})"

check("OCC API + service key", api_check)
sys.exit(1 if failed else 0)
PY
