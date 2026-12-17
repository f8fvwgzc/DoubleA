#!/usr/bin/env bash
# Makes oce-svc's own role and schema on the shared Postgres (R38). Idempotent; needs `make infra-up`.
# The `oce` role owns schema `oce` only: no rights on `work`, no cross-schema joins.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a
: "${OCE_PG_PASSWORD:?OCE_PG_PASSWORD missing: run make env}"
# The password goes in through the environment (`-e NAME` copies it from this shell), never on a command line.
export OCE_PG_PASSWORD
docker exec -i -e OCE_PG_PASSWORD doublea-postgres psql -q -v ON_ERROR_STOP=1 -U "$PG_USER" -d "$PG_DB" \
  -v u="${OCE_PG_USER:-oce}" <<'SQL'
\getenv pw OCE_PG_PASSWORD
SELECT format('CREATE ROLE %I LOGIN', :'u') WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'u') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'u', :'pw') \gexec
SELECT format('CREATE SCHEMA IF NOT EXISTS oce AUTHORIZATION %I', :'u') \gexec
SELECT format('ALTER SCHEMA oce OWNER TO %I', :'u') \gexec
SELECT format('ALTER ROLE %I SET search_path = oce', :'u') \gexec
SELECT format('REVOKE CREATE ON SCHEMA public FROM %I', :'u') \gexec
SQL
echo "oce role + schema ready"
