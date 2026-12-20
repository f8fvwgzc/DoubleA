# Local development

No Kubernetes for dev, except OpenClaw Enterprise on a local k3d cluster (R88, see below).
`make oce-k8s` (R91) is not for dev: it installs oce-svc and OCE on a cluster you name ([deploy.md](deploy.md)). Infra runs in Docker
Compose; services run on the host.
`k8s/` is parked for a later deploy phase ([deploy.md](deploy.md)).

## 1. Infra
```
make infra-up      # docker compose -f infra/local/compose.yaml up -d
make infra-down    # stop (volumes are kept)
```
| Container | Image | Volume |
|---|---|---|
| `doublea-postgres` | `pgvector/pgvector:pg18` | `doublea_pg` |
| `doublea-redis` | `redis:8-alpine` | `doublea_redis` |
| `doublea-neo4j` | `neo4j:2026-community` | `doublea_neo4j` |
| `doublea-minio` | `cgr.dev/chainguard/minio:latest` | `doublea_minio` |

Never `docker compose down -v` and never remove volumes.

## 2. Services
Each Python service has its own `.venv` made by `uv` (Python 3.15) and reads `.env` in its folder
(copy from `.env.example`; `make setup` does this once).
```
make setup         # uv sync for every service + npm install in frontend
make migrate       # alembic upgrade head
make seed          # dev users + demo workspace (idempotent)
make work          # uvicorn --reload on :8100 (--timeout-graceful-shutdown 2: open SSE streams don't block reload)
make context       # :8101
make oce           # :8102
make frontend      # vite on 127.0.0.1:5173, proxies /api → :8100
make openapi       # work-svc OpenAPI → frontend/src/api/gen (= cd frontend && npm run api:sync)
```
Frontend checks: `cd frontend && npm run check` (typecheck, lint, API code up to date).

Agentic (R31, R53–R55; off until `make agentic-on`):
```
make oce-db oce-migrate   # role + schema `oce`, then its Alembic head
make sandbox-image        # build doublea-sandbox:<codex version>, Codex from npm @openai/codex (code runs, once)
make agentic-on           # NON_AGENTIC=FALSE in .env; restart work-svc and oce-svc
make oce                  # oce-svc :8102 (workers + scheduler start with it)
```
OpenAI: Organization settings in the app (or `OPENAI_API_KEY` / `OPENAI_MODELS` in `.env` as a dev fallback).
Chat and plan runs go to OpenClaw Enterprise (R88; without OCE running they fail with a clear message, and
"+ New agent" answers 503: every agent is also an Agent in OCE, R90); Codex code runs work. `.env` (R90):
`OCE_AGENT_IDLE_S` replaces `OCE_VARIANT_IDLE_S` (the old name is still read), new `OCE_CONSOLE_URL` (where a
browser opens the OCE Console; empty = `OCC_URL`; locally the origin that `make oce-console` prints). `OCC_URL` and
`OCC_API_KEY` are read once per process: after `make oce-key`, stop and start oce-svc. At most
`OCE_MAX_RUNNING_AGENTS` (2) agents run at once. `make agentic-up`, `agentic-down`, `openclaw-logs` and `openclaw-ui` are gone. OCE runs on a
local k3d cluster: `make oce-tools oce-src oce-up`, then `make oce-check` (Console, admin sign-in, API key). Docker
Desktop needs about 12 GB memory for the first build. Details and sign-in:
[services/oce-svc/docs/oce.md](../services/oce-svc/docs/oce.md); per environment:
[deploy.md](deploy.md#openclaw-enterprise-by-environment-r88).

## Ingress: one port, cloud host names (R41)
`make infra-up` or `make ingress-up` starts nginx (`infra/local/ingress/`, container `doublea-ingress`) on
`127.0.0.1:8080`. It stands in for F5 ([deploy.md](deploy.md)).

| URL | Goes to |
|---|---|
| http://doublea.localhost:8080 | the app: Vite (`make frontend`); `/api` → work-svc `:8100` (SSE, WebSocket). `/rpc` is never routed. |
| http://localhost:8080 | Microsoft Entra ID callbacks only (Entra takes plain http only on `localhost`). |

`*.localhost` resolves to 127.0.0.1 in Chrome, Edge and Firefox with no setup. Safari and `curl` on older macOS
may not: add `127.0.0.1 doublea.localhost` to `/etc/hosts` if a name does not resolve.
Vite and work-svc on other ports: `INGRESS_VITE_PORT=… INGRESS_WORK_PORT=… make ingress-up`.

## Dev logins
`make seed` creates the test users. Emails and the shared dev password are in
`services/work-svc/.env` (`SEED_*`). The dual-role user is platform_admin **and** workspace_admin,
so login shows the role picker.
