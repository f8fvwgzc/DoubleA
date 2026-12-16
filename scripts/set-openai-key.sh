#!/usr/bin/env bash
# Stores your OpenAI API key in a k8s Secret. The key is typed hidden and never logged.
set -euo pipefail
CTX="${KCTX:-docker-desktop}"
k() { kubectl --context "$CTX" -n doublea "$@"; }
read -r -s -p "OpenAI API key: " KEY; echo
[ -n "$KEY" ] || { echo "empty key"; exit 1; }
k create secret generic doublea-openai --from-literal=api_key="$KEY" --dry-run=client -o yaml | k apply -f - >/dev/null
unset KEY
k rollout restart deploy/openclaw deploy/oce-svc >/dev/null 2>&1 || true
echo "saved secret/doublea-openai and restarted openclaw + oce-svc"
