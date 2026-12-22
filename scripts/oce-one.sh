#!/usr/bin/env bash
# OpenClaw Enterprise and oce-svc on this one computer, installed as on a real cluster (R92): `make oce-one CMD=up`.
# It makes a Kubernetes cluster of its own in Docker (k3d, `oce-one`), builds both images and runs scripts/oce_k8s.
# Nothing is installed globally and ~/.kube/config is untouched. Settings: ./oce-one.env, at least OPENAI_API_KEY.
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=oce-one STATE="$PWD/.data/oce-one" CMD="${1:-help}"
API_PORT="${OCE_ONE_API_PORT:-8102}" HTTPS_PORT="${OCE_ONE_HTTPS_PORT:-8443}" BIND="${OCE_ONE_BIND:-127.0.0.1}"
K3S=docker.io/rancher/k3s:v1.36.4-k3s1
export PATH="$PWD/.tools/bin:$PATH" KUBECONFIG="$STATE/kubeconfig" UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
umask 077

say() { printf '%s\n' "$*"; }
stop() { say "$*" >&2; exit 1; }
there() { k3d cluster list --no-headers 2>/dev/null | awk '{print $1}' | grep -qx "$NAME"; }
installer() {
  KUBE_CONTEXT="k3d-$NAME" OCE_DOMAIN=oce.localhost OCE_HTTPS_PORT="$HTTPS_PORT" OCE_K8S_FILE=oce-one.env \
    OCE_ADMIN_EMAIL="$EMAIL" uv run --no-project --python 3.15.2 python scripts/oce_k8s "$@"
}
known() { # the ports and the first administrator are fixed when the cluster is made
  local given="${OCE_ADMIN_EMAIL:-}"
  [[ -n "$given" || ! -f oce-one.env ]] || given="$(sed -n 's/^\(export \)\{0,1\}OCE_ADMIN_EMAIL=//p' oce-one.env | tail -1 | tr -d "\"' ")"
  EMAIL=admin@example.com
  [[ ! -f "$STATE/ports" ]] || . "$STATE/ports"
  EMAIL="${given:-$EMAIL}"
}

ready() { # the API answers, and OpenClaw Enterprise behind it
  local got=""
  for _ in $(seq 150); do
    got="$(printf 'x-api-key: %s' "$(cat "$STATE/admin-key")" |
      curl -s --noproxy '*' -m 5 -H @- "http://127.0.0.1:$API_PORT/v1/status" || true)"
    [[ "$got" == *'"openclaw_enterprise":"ok"'* ]] && return
    sleep 2
  done
  stop "not ready after 5 minutes at http://127.0.0.1:$API_PORT/v1: ${got:-no answer}"
}

up() { # up, or upgrade
  docker info >/dev/null 2>&1 || stop "Docker does not run"
  local mem; mem="$(docker info -f '{{.MemTotal}}')"
  ((mem > 7500000000)) || say "warning: Docker has $((mem / 1000000000)) GB of memory; this needs about 8"
  ./scripts/oce-tools.sh
  touch oce-one.env && chmod 600 oce-one.env
  grep -q '^OPENAI_API_KEY=.' oce-one.env || [[ -n "${OPENAI_API_KEY:-}" ]] ||
    say "note: no OPENAI_API_KEY in oce-one.env; set the key later through the API"
  mkdir -p "$STATE"
  known
  if there; then
    k3d cluster start "$NAME" >/dev/null 2>&1 || true
  else
    k3d cluster create "$NAME" --image "$K3S" --k3s-arg '--disable=traefik@server:0' --no-lb \
      --api-port "127.0.0.1:${OCE_ONE_K8S_PORT:-6550}" \
      -p "$BIND:$API_PORT:30102@server:0:direct" -p "127.0.0.1:$HTTPS_PORT:443@server:0:direct" \
      --kubeconfig-update-default=false --kubeconfig-switch-context=false --wait
    printf 'BIND=%q API_PORT=%q HTTPS_PORT=%q EMAIL=%q\n' "$BIND" "$API_PORT" "$HTTPS_PORT" "$EMAIL" > "$STATE/ports"
  fi
  k3d kubeconfig get "$NAME" > "$KUBECONFIG"

  say "images"
  export BUILDX_NO_DEFAULT_ATTESTATIONS=1 # they hold the time: the same image would get a new id each time
  docker build -q -f services/oce-svc/Dockerfile -t doublea/oce-svc:one . >/dev/null
  docker build -q --build-arg CODEX_VERSION=0.177.4 -t doublea-sandbox:0.177.4 infra/local/sandbox >/dev/null
  # named after its content: a new image restarts oce-svc, the same one does not
  local id; id="$(docker image inspect -f '{{.Id}}' doublea/oce-svc:one)"; id="${id#sha256:}"
  export OCE_SVC_IMAGE="doublea/oce-svc:${id:0:12}" SANDBOX_IMAGE=doublea-sandbox:0.177.4
  docker tag doublea/oce-svc:one "$OCE_SVC_IMAGE"
  local i now="" new=()
  for i in "$OCE_SVC_IMAGE" "$SANDBOX_IMAGE"; do # only what the cluster does not have yet
    local line; line="$i $(docker image inspect -f '{{.Id}}' "$i")"
    now+="$line"$'\n'
    grep -qxF "$line" "$STATE/images" 2>/dev/null &&
      docker exec "k3d-$NAME-server-0" crictl inspecti -q "$i" >/dev/null 2>&1 || new+=("$i")
  done
  ((${#new[@]} == 0)) || k3d image import -c "$NAME" "${new[@]}" >/dev/null
  printf '%s' "$now" > "$STATE/images"

  # a check that fails (e.g. OpenAI refused the key) is told, and the API is opened all the same: it can be mended there
  local fine=0
  installer "$CMD" || fine=1
  ((fine == 0)) || kubectl -n oce-svc rollout status deploy/oce-svc --timeout=5s >/dev/null 2>&1 || exit 1
  local net; net="$(docker network inspect -f '{{(index .IPAM.Config 0).Subnet}}' "k3d-$NAME")"
  kubectl apply -f - >/dev/null <<Y
apiVersion: v1
kind: Service
metadata: { name: oce-svc-here, namespace: oce-svc }
spec:
  type: NodePort
  selector: { app.kubernetes.io/name: oce-svc }
  ports: [{ port: 8102, nodePort: 30102 }]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: oce-svc-here, namespace: oce-svc }
spec:
  podSelector: { matchLabels: { app.kubernetes.io/name: oce-svc } }
  policyTypes: [Ingress]
  ingress: [{ from: [{ ipBlock: { cidr: "$net" } }], ports: [{ protocol: TCP, port: 8102 }] }]
Y
  kubectl -n oce-svc get secret oce-svc -o jsonpath='{.data.OCE_ADMIN_KEY}' | base64 -d > "$STATE/admin-key"
  kubectl -n oce-system get secret occ-bootstrap-credentials -o jsonpath='{.data.admin-password}' | base64 -d > "$STATE/console-password"
  local code=000
  for _ in $(seq 30); do
    code="$(curl -s --noproxy '*' -o /dev/null -m 5 -w '%{http_code}' "http://127.0.0.1:$API_PORT/v1/status" || true)"
    [[ "$code" == 401 ]] && break
    sleep 1
  done
  [[ "$code" == 401 ]] || stop "the API does not answer at http://127.0.0.1:$API_PORT/v1 ($code)"
  cat <<T

API        http://127.0.0.1:$API_PORT/v1
           admin key: .data/oce-one/admin-key
Console    https://console.oce.localhost:$HTTPS_PORT/console/
           $EMAIL, password: .data/oce-one/console-password   (first \`make oce-one CMD=ca\`, then trust oce-ca.crt)
Try it     make oce-try URL=http://127.0.0.1:$API_PORT/v1
T
  ((fine == 0)) || stop "One check failed: see FAIL above. Mend it and run this again."
}

case "$CMD" in
  up | upgrade) up ;;
  check | ca | key) there || stop "there is no cluster yet: make oce-one CMD=up"; known; installer "$CMD" ;;
  stop) k3d cluster stop "$NAME" ;;
  start) there || stop "there is no cluster yet: make oce-one CMD=up"; known; k3d cluster start "$NAME" && ready && say "ready" ;;
  delete)
    [[ "${CONFIRM:-}" == 1 ]] || stop "this deletes the cluster $NAME with all its data: make oce-one CMD=delete CONFIRM=1"
    k3d cluster delete "$NAME" && rm -rf "$STATE" ;;
  *) say "make oce-one CMD=up|upgrade|check|key|ca|stop|start|delete"; exit 2 ;;
esac
