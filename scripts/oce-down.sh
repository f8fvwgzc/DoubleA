#!/usr/bin/env bash
# Pause local OpenClaw Enterprise (R88): stop its k3d cluster; data is kept and `make oce-up` starts it again.
# The cluster name comes from occ's state file; without it nothing is stopped (k3d would pick its default cluster).
set -euo pipefail
cd "$(dirname "$0")/.."
STATE=.data/oce/state
[[ -f "$STATE/state.json" ]] || { echo "OCE is not set up (no $STATE/state.json)" >&2; exit 1; }
name="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("cluster") or "")' "$STATE/state.json")"
[[ -n "$name" ]] || { echo "no cluster name in $STATE/state.json" >&2; exit 1; }
PATH="$PWD/.tools/bin:$PATH" k3d cluster stop "$name"
