#!/usr/bin/env bash
# Start OpenClaw Enterprise locally (R88): OCC + PostgreSQL + Agents on a loopback-only k3d cluster made by OCE's
# own `occ dev up` (Kubernetes-only profile, no OpenShell: it needs AMD64 Linux). First run creates the cluster
# (slow: builds the OCE images); later runs just start the stopped cluster. Never installs anything: the pinned
# tools come from `make oce-tools`, the source and `occ` from `make oce-src`. Keys are never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
caller_na="${NON_AGENTIC-}"; caller_na_set="${NON_AGENTIC+x}"
[[ -f .env ]] && set -a && . ./.env && set +a
# Like `uv run --env-file` (how the services start): a NON_AGENTIC already in the shell wins over .env.
[[ -n "$caller_na_set" ]] && NON_AGENTIC="$caller_na"

# Same rule as doublea_common.env_flag: unset → TRUE; 1/true/yes/on (any case) → TRUE; anything else → FALSE.
flag="$(printf '%s' "${NON_AGENTIC-TRUE}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"
if [[ "$flag" =~ ^(1|true|yes|on)$ ]]; then
  echo "NON_AGENTIC=TRUE: OpenClaw Enterprise stays off (set NON_AGENTIC=FALSE in .env)" >&2; exit 1
fi
export PATH="$PWD/.tools/bin:$PATH"
for t in k3d helm kubectl; do
  [[ -x ".tools/bin/$t" ]] || { echo "$t missing in .tools/bin: run \`make oce-tools\`" >&2; exit 1; }
done
OCC="$PWD/.data/oce/src/bin/occ"
[[ -x "$OCC" ]] || { echo "occ missing: run \`make oce-src\`" >&2; exit 1; }

# Docker Desktop (macOS): the k3d node gets the VM resolver 192.168.65.254, which the k3d network cannot reach, so
# every image pull stalls ("lookup registry-1.docker.io: Try again"); `k3d` (k3d's default) gives the same. Docker's
# embedded 127.0.0.11 works but is loopback: occ refuses it and CoreDNS would loop. So default to a public IPv4
# resolver (checked 2026-12-17: 1.1.1.1 and 8.8.8.8 answer from the node). Set OCE_K3D_DNS_RESOLVER to override.
if [[ -z "${OCE_K3D_DNS_RESOLVER:-}" && "$(uname -s)" == Darwin ]]; then OCE_K3D_DNS_RESOLVER=1.1.1.1; fi
STATE="$PWD/.data/oce/state"
API_PORT="${OCE_API_PORT:-3000}"
CLUSTER="${OCE_CLUSTER:-occ-dev-doublea}"  # occ requires the occ-dev- prefix
OCC_URL="${OCC_URL:-http://127.0.0.1:${API_PORT}}"

node_dns_ok() { docker exec "k3d-$1-server-0" nslookup registry-1.docker.io >/dev/null 2>&1; }

# A restarted node keeps its resolver, but check anyway: with broken DNS every pull stalls silently.
fix_node_dns() {
  local name="$1" node="k3d-$1-server-0"
  node_dns_ok "$name" && return 0
  if ! [[ "${OCE_K3D_DNS_RESOLVER:-}" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then
    echo "warning: k3d node $node cannot resolve registry-1.docker.io; set OCE_K3D_DNS_RESOLVER in .env" >&2; return 0
  fi
  echo "k3d node DNS broken: pointing $node at $OCE_K3D_DNS_RESOLVER"
  docker exec "$node" sh -c "printf 'nameserver %s\noptions ndots:0\n' '$OCE_K3D_DNS_RESOLVER' > /etc/resolv.conf"
  kubectl --kubeconfig "$STATE/kubeconfig" -n kube-system delete pod -l k8s-app=kube-dns --wait=false >/dev/null || true
  node_dns_ok "$name" || echo "warning: $node still cannot resolve registry-1.docker.io" >&2
}

wait_ready() {
  for _ in $(seq 1 120); do
    curl -fsS -o /dev/null "$OCC_URL/healthz" 2>/dev/null && return 0
    curl -sS -o /dev/null -w '%{http_code}' "$OCC_URL/installation" 2>/dev/null | grep -qE '^(200|401|403)$' && return 0
    sleep 5
  done
  echo "OCC did not answer at $OCC_URL" >&2; return 1
}

if pgrep -f "$OCC dev up" >/dev/null; then
  echo "an \`occ dev up\` is already running; wait for it (log: .data/oce/logs/)" >&2; exit 1
fi
if [[ -f "$STATE/state.json" ]]; then
  name="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("cluster") or "")' "$STATE/state.json" 2>/dev/null || true)"
  name="${name:-$CLUSTER}"
  if ! k3d cluster list "$name" >/dev/null 2>&1 || [[ ! -f "$STATE/initial-admin-service-key.json" ]]; then
    echo "$STATE is left from an unfinished run (no cluster $name or no service key): \`make oce-destroy CONFIRM=1\`, then \`make oce-up\`" >&2
    exit 1
  fi
  k3d cluster start "$name"
  fix_node_dns "$name"
  wait_ready
  echo "OpenClaw Enterprise is up: $OCC_URL"
else
  [[ -e "$STATE" ]] && { echo "$STATE exists without state.json: a failed first run; see \`make oce-destroy\`" >&2; exit 1; }
  mkdir -p "$(dirname "$STATE")"
  (
    cd .data/oce/src
    env OPENCLAW_DEV_PORT="$API_PORT" \
      OCC_DEVELOPMENT_BROWSER_PORT="${OCE_BROWSER_PORT:-8443}" \
      OCC_DEVELOPMENT_KUBERNETES_API_PORT="${OCE_K8S_API_PORT:-6443}" \
      OCC_DEVELOPMENT_STATE_DIRECTORY="$STATE" \
      OCC_DEVELOPMENT_KUBERNETES_CLUSTER="$CLUSTER" \
      OCC_DEVELOPMENT_COMPUTE_DRIVER=kubernetes \
      OCC_DEVELOPMENT_SANDBOX_DRIVER=none \
      OCC_DEVELOPMENT_CONTAINER_ENGINE=docker \
      OCC_DEVELOPMENT_STARTUP_TIMEOUT_SECONDS="${OCE_STARTUP_TIMEOUT_S:-1800}" \
      ${OCE_K3D_DNS_RESOLVER:+OCC_DEVELOPMENT_K3D_DNS_RESOLVER="$OCE_K3D_DNS_RESOLVER"} \
      ${OCE_CODEX_VERIFICATION_MODE:+OCC_DEVELOPMENT_CODEX_VERIFICATION_MODE="$OCE_CODEX_VERIFICATION_MODE"} \
      "$OCC" dev up
  )
fi
./scripts/oce-key.sh
