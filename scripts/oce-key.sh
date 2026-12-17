#!/usr/bin/env bash
# Put the OCC bootstrap service key (written by `occ dev up` into .data/oce/state) into .env as OCC_API_KEY, so
# oce-svc can call OpenClaw Enterprise (R88). The key is never printed or put on a command line: python reads it
# from the 0600 state file, checks it against OCC, and rewrites .env through a 0600 temp file.
# A working OCC_API_KEY already in .env is kept (so `make oce-up` never puts the bootstrap key back over a renewed
# one); OCC_KEY_FILE=FILE replaces it with the key in FILE. The bootstrap key expires 30 days after registration and
# the Console cannot issue keys: renew with `occ service-key create --service-principal ID --name NAME
# --expires-in-days 1-365 --out FILE` (needs the principal ID; open item for step 3), then OCC_KEY_FILE=FILE.
set -euo pipefail
cd "$(dirname "$0")/.."
given="${OCC_KEY_FILE:-}"
[[ -f .env ]] || { echo "no .env: run \`make env\` first" >&2; exit 1; }
set -a; . ./.env; set +a
KEY_FILE="${given:-.data/oce/state/initial-admin-service-key.json}"
[[ -f "$KEY_FILE" ]] || { echo "no $KEY_FILE: run \`make oce-up\` first" >&2; exit 1; }
OCC_URL="${OCC_URL:-http://127.0.0.1:${OCE_API_PORT:-3000}}"
export OCE_KEY_GIVEN="${given:+1}"

# The current .env key comes in through the environment (never argv); the file key is read inside python.
python3 -I - "$KEY_FILE" .env "$OCC_URL" <<'PY'
import json, os, sys, tempfile, urllib.error, urllib.request

key_file, env_file, url = sys.argv[1:4]


def works(key: str) -> bool:
    req = urllib.request.Request(f"{url}/installation", headers={"x-api-key": key})
    try:
        urllib.request.urlopen(req, timeout=15).close()
        return True
    except urllib.error.HTTPError:
        return False
    except OSError as e:
        sys.exit(f"OCC did not answer at {url} ({type(e).__name__})")


current = os.environ.get("OCC_API_KEY", "")
if not os.environ.get("OCE_KEY_GIVEN") and current and works(current):
    print(f"OCC_API_KEY in .env still works against {url}: kept")
    sys.exit(0)
key = (json.load(open(key_file)).get("data") or {}).get("key") or ""
if not key.startswith("occ_"):
    sys.exit(f"{key_file} has no data.key")
if not works(key):
    sys.exit(f"OCC refused the key in {key_file} (expired or revoked?): renew it, then OCC_KEY_FILE=FILE make oce-key")

lines = [l for l in open(env_file).read().splitlines() if not l.startswith(("OCC_API_KEY=", "OCC_URL="))]
lines += [f"OCC_URL={url}", f"OCC_API_KEY={key}"]
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(env_file)), prefix=".env.")
with os.fdopen(fd, "w") as f:
    f.write("\n".join(lines) + "\n")
os.chmod(tmp, 0o600)
os.replace(tmp, env_file)
print(f"OCC_API_KEY and OCC_URL={url} saved in .env (key checked against OCC)")
print("oce-svc reads them once at start: stop and start it (make oce) to use the new key")
PY
