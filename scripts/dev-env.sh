#!/usr/bin/env bash
# Makes the repo-root .env once, with random dev passwords. Git-ignored. Safe to re-run (keeps an existing .env).
set -euo pipefail
cd "$(dirname "$0")/.."
rand() { openssl rand -hex "${1:-16}"; }
# Keys added after .env was first made: append them with fresh random values (never overwrite).
ensure() { grep -q "^$1=." .env || { sed -i '' "/^$1=$/d" .env 2>/dev/null || true; echo "$1=$2" >> .env; echo "added $1 to .env"; }; }
if [[ -f .env ]]; then
  echo "keep .env"
  ensure OCE_PG_PASSWORD "$(rand)"
  exit 0
fi
sed \
  -e "s/^PG_PASSWORD=.*/PG_PASSWORD=$(rand)/" \
  -e "s/^NEO4J_PASSWORD=.*/NEO4J_PASSWORD=$(rand)/" \
  -e "s/^MINIO_SECRET_KEY=.*/MINIO_SECRET_KEY=$(rand)/" \
  -e "s/^JWT_SECRET=.*/JWT_SECRET=$(rand 32)/" \
  -e "s/^SEED_PASSWORD=.*/SEED_PASSWORD=dev-$(rand 4)/" \
  -e "s/^OCE_PG_PASSWORD=.*/OCE_PG_PASSWORD=$(rand)/" \
  .env.example > .env
echo "made .env (dev logins: SEED_* lines)"
