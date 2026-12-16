#!/usr/bin/env bash
# Creates random secrets in the cluster once. Nothing is written to git or to disk.
# Existing secrets are kept (safe to re-run).
set -euo pipefail
CTX="${KCTX:-docker-desktop}"
k() { kubectl --context "$CTX" -n doublea "$@"; }
rand() { openssl rand -hex "${1:-24}"; }
mk() { # name, then key=value pairs
  local name=$1; shift
  if k get secret "$name" >/dev/null 2>&1; then echo "keep   secret/$name"; return; fi
  local args=()
  for kv in "$@"; do args+=(--from-literal="$kv"); done
  k create secret generic "$name" "${args[@]}" >/dev/null && echo "create secret/$name"
}
mk doublea-db username=doublea password="$(rand)"
mk doublea-neo4j auth="neo4j/$(rand)"
mk doublea-minio access_key=doublea secret_key="$(rand)"
mk doublea-jwt secret="$(rand 32)"
mk doublea-admin email="admin@doublea.local" password="$(rand 8)"
mk doublea-openclaw gateway_token="$(rand 32)"
