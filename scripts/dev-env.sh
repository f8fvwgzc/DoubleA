#!/usr/bin/env bash
# Makes the repo-root .env once, with random dev passwords and keys. Git-ignored. Safe to re-run (keeps an existing .env).
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077  # .env holds secrets: owner-only
rand() { openssl rand -hex "${1:-16}"; }
# Fernet key for SECRETS_KEY: 32 random bytes, URL-safe base64.
fernet() { openssl rand -base64 32 | tr '+/' '-_'; }
# Keys added after .env was first made: append them with fresh random values. Never overwrites a value:
# a changed SECRETS_KEY would make stored workspace secrets unreadable. Portable (no sed -i).
ensure() {
  grep -q "^$1=." .env && return 0
  { grep -v "^$1=\$" .env || true; } > .env.tmp
  cat .env.tmp > .env && rm -f .env.tmp
  echo "$1=$2" >> .env
  echo "added $1 to .env"
}
if [[ -f .env ]]; then
  echo "keep .env"
  chmod 600 .env
  ensure DOUBLEA_DEV TRUE
  ensure OCE_PG_PASSWORD "$(rand)"
  ensure JWT_SECRET "$(rand 32)"
  ensure SECRETS_KEY "$(fernet)"
  ensure OCE_ADMIN_KEY "$(rand 32)"
  exit 0
fi
sed \
  -e "s|^PG_PASSWORD=.*|PG_PASSWORD=$(rand)|" \
  -e "s|^NEO4J_PASSWORD=.*|NEO4J_PASSWORD=$(rand)|" \
  -e "s|^MINIO_SECRET_KEY=.*|MINIO_SECRET_KEY=$(rand)|" \
  -e "s|^JWT_SECRET=.*|JWT_SECRET=$(rand 32)|" \
  -e "s|^SEED_PASSWORD=.*|SEED_PASSWORD=dev-$(rand 4)|" \
  -e "s|^OCE_PG_PASSWORD=.*|OCE_PG_PASSWORD=$(rand)|" \
  -e "s|^SECRETS_KEY=.*|SECRETS_KEY=$(fernet)|" \
  -e "s|^OCE_ADMIN_KEY=.*|OCE_ADMIN_KEY=$(rand 32)|" \
  .env.example > .env
echo "made .env (dev logins: SEED_* lines)"
