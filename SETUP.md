# DoubleA setup guide

How to configure and run DoubleA: on your machine, with agents on, and what is planned for Azure.
For people and for AI agents (Codex reads [AGENTS.md](AGENTS.md) first, then this file).
When this guide and the code disagree, the code wins: fix the guide in the same change.

Secrets never go in git and never in this file. Every secret below is named, never shown.
`.gitignore` covers `.env`, its copies (`.env.*`, except `.env.example`), `.data/` and key files (`*.pem`, `*.key`).

## 1. What runs where

| Process | Host port | Started by | Job |
|---|---|---|---|
| frontend (Vite, SolidJS) | 127.0.0.1:5173 | `make frontend` | The UI. Proxies `/api` to work-svc. |
| work-svc | 127.0.0.1:8100 | `make work` | Main API: auth, Cedar, all work data. |
| context-svc | 127.0.0.1:8101 | `make context` | Knowledge graph, search, repository indexing. |
| oce-svc | 127.0.0.1:8102 | `make oce` | Agents and runs. Idle when `NON_AGENTIC=TRUE`. |
| ingress (nginx) | 127.0.0.1:8080 | `make infra-up` | One URL like the cloud: `http://doublea.localhost:8080`. Entra callbacks on `localhost:8080`. |
| docs site (Next.js) | :4000 | `make docs` | Docs, EN + JA. |
| Postgres + pgvector | 127.0.0.1:5442 | `make infra-up` | Schemas `work` (work-svc) and `oce` (oce-svc). |
| Redis | 127.0.0.1:6389 | `make infra-up` | Token revocation, realtime, queues, caches. |
| Neo4j | 127.0.0.1:7484 (HTTP), 7697 (bolt) | `make infra-up` | context-svc graph and vectors. |
| MinIO | 127.0.0.1:9100 (API), 9101 (console) | `make infra-up` | Attachments and code snapshots. |
| OCE on k3d: OCC API | 127.0.0.1:3000 | `make oce-up` | Agent chat and plan runs (agentic mode only). |
| OCE on k3d: Console, k8s API | 127.0.0.1:8443, 127.0.0.1:6443 | `make oce-up` | Operator console; cluster API. |

The old OpenClaw gateway on port 18789 is gone (removed in R88). Nothing listens there.
OpenClaw Enterprise (OCE) replaced it: see [Path B](#4-path-b-agentic-mode-sandbox-image--openclaw-enterprise-on-k3d).

Who calls whom:

```text
browser ─> ingress :8080 ─┬─ /      ─> Vite :5173
                          └─ /api   ─> work-svc :8100   (REST, SSE, WebSocket; /rpc is never exposed)
browser ─> Vite :5173 ──── /api   ─> work-svc :8100   (Vite proxy)
work-svc    ─> Postgres (work), Redis, MinIO; JSON-RPC ─> context-svc :8101, oce-svc :8102
context-svc ─> Neo4j, Redis, MinIO; JSON-RPC ─> work-svc (sync, OpenAI key, GitHub tokens)
oce-svc     ─> Postgres (oce), Redis; JSON-RPC ─> work-svc, context-svc; HTTP (x-api-key) ─> OCC :3000
oce-svc     ─> docker run doublea-sandbox (one Codex container per code run) ─> oce-svc /mcp
```

All Python services start with `uv run --env-file ../../.env`: one `.env` at the repo root, read once at start.

## 2. Prerequisites

| Tool | Version | Needed for |
|---|---|---|
| Docker Desktop (or Docker Engine + Compose v2) | recent | Infra. For agentic mode: about 12 GB memory and 20 GB free disk. |
| make, git, curl, openssl, python3 | any recent | Makefile and `scripts/`. |
| uv | 0.13.8 or newer (tested 0.13.8; an older uv may not know the 3.15.2 download) | Python. `make setup` installs Python 3.15.2 into `.tools/python` (repo-local, see Path A step 3). |
| Node.js + npm | Node 22.12+ (Vite 8); tested 22.12.0, npm 11.6.2 | Frontend. |
| pnpm | 10.18.1 | `make openapi` and the docs site. |
| Node for docs | 22.18+ (`docs-site/.nvmrc`: 24.18.0; `make docs` uses nvm's copy when present) | Docs site only. |
| Go | 1.27.3+ | `make oce-src` only (builds the OCE `occ` CLI). |

Tested on macOS (Apple Silicon) with Docker Desktop. On Linux, see the notes in [section 10](#10-health-checks-and-troubleshooting).
Installing global tools is the user's choice. Agents must ask first (AGENTS.md).
OCE tools (k3d, helm, kubectl) are not global: `make oce-tools` puts them in `.tools/bin`.

## 3. Path A: local dev (the supported path)

Infra runs in Docker Compose. Services run on the host with uv and npm. This gives the plain app
(`NON_AGENTIC=TRUE`, the default in `.env.example`). Run the steps in order, from the repo root.

1. Clone the repo and enter it.
   ```bash
   git clone https://github.com/f8fvwgzc/DoubleA.git && cd DoubleA
   ```
2. Make `.env` from `.env.example`. It fills random dev values for `PG_PASSWORD`, `NEO4J_PASSWORD`,
   `MINIO_SECRET_KEY`, `JWT_SECRET`, `SEED_PASSWORD`, `OCE_PG_PASSWORD` and `SECRETS_KEY` (a Fernet key), and sets
   `DOUBLEA_DEV=TRUE`. It keeps an existing `.env` and only adds missing keys (never replaces a value), owner-only.
   ```bash
   make env
   ```
3. Install Python 3.15.2 (repo-local), one `.venv` for all services, and the frontend packages.
   `UV_PYTHON_INSTALL_BIN=0` stops uv from also linking `python3.15` into `~/.local/bin`.
   ```bash
   UV_PYTHON_INSTALL_BIN=0 make setup
   ```
4. Check that `SECRETS_KEY` is set (`make env` fills it once; without it, saving Organization settings fails
   with 503). Prints `ok`; if not, run `make env` again.
   ```bash
   grep -q '^SECRETS_KEY=.' .env && echo ok
   ```
5. Start the infra (Postgres, Redis, Neo4j, MinIO, ingress).
   ```bash
   make infra-up
   ```
6. Wait until Postgres accepts TCP connections (up to 2 minutes). On a first start the image runs a temporary
   socket-only server, so a plain `pg_isready` can pass too early; `-h 127.0.0.1` waits for the real one.
   The last command prints `accepting connections` when ready.
   ```bash
   for i in $(seq 60); do docker exec doublea-postgres pg_isready -q -h 127.0.0.1 && break; sleep 2; done; docker exec doublea-postgres pg_isready -h 127.0.0.1
   ```
7. Create the `work` schema and the `vector` extension.
   ```bash
   make migrate
   ```
8. Create the dev users and the "DoubleA" workspace. Safe to re-run.
   ```bash
   make seed
   ```
9. Wait until Neo4j answers (up to 2 minutes; prints `200` when ready). context-svc sets up the graph only at start.
   ```bash
   for i in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:7484/ && break; sleep 2; done; curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7484/
   ```
10. Start each service in its own terminal and leave it running. `make oce` is optional here: with
    `NON_AGENTIC=TRUE` it starts but does nothing.
    ```bash
    make work       # terminal 1: work-svc :8100
    make context    # terminal 2: context-svc :8101
    make frontend   # terminal 3: Vite on 127.0.0.1:5173
    ```
    context-svc logs `graph schema: ... created` at start. If it logs `Neo4j not ready` instead, restart it once
    Neo4j answers: work sync, embeddings and document loops start only at start, and `/healthz` can still say `ok`.
11. Open http://localhost:5173 (direct) or http://doublea.localhost:8080 (through the ingress). Sign in with the
    email in `SEED_DUAL_EMAIL` and the password in `SEED_PASSWORD` (both in `.env`).

| Seed variable | User | Roles |
|---|---|---|
| `SEED_DUAL_EMAIL` | Ada Admin | platform_admin + workspace_admin of "DoubleA" (login asks which role) |
| `SEED_OWNER_EMAIL` | Toma Owner | member; owner of team Engineering |
| `SEED_MEMBER_EMAIL` | Mina Member | member; project lead |
| `SEED_GUEST_EMAIL` | Gus Guest | guest |

All four share `SEED_PASSWORD`. The seed creates no agents.
Day to day: `make infra-up`, then the services. To stop: Ctrl-C each service, then `make infra-down`
(stops containers, keeps volumes).

### Use only oce-svc, from your own project

Other projects need none of the above. One document: [OCE-API.md](services/oce-svc/docs/OCE-API.md). On Kubernetes,
`make oce-k8s CMD=up` installs OpenClaw Enterprise and oce-svc completely configured; `make oce-one CMD=up` does it on this
computer alone, in a cluster of its own. `make oce-setup` prepares only oce-svc, without the rest of DoubleA.

## 4. Path B: agentic mode (sandbox image + OpenClaw Enterprise on k3d)

There is no `agentic` Compose profile. Agentic mode is three parts:
- the `sandbox` Compose profile: build only, makes the Codex image `doublea-sandbox:<CODEX_VERSION>`;
- the `oce` role and schema in the same Postgres;
- OpenClaw Enterprise (OCE) on a local k3d cluster `occ-dev-doublea`, made by `scripts/oce-*.sh`.

Chat and plan runs go to OCE. Code runs use Codex in one Docker container per run.
Details: [services/oce-svc/docs/oce.md](services/oce-svc/docs/oce.md), [specs/oce-svc.md](specs/oce-svc.md).
Finish Path A first, then run these in order.

1. Create the `oce` role and schema (`make oce-db` runs first), then apply oce-svc's migrations.
   ```bash
   make oce-migrate
   ```
2. Build the Codex sandbox image (once per `CODEX_VERSION`).
   ```bash
   make sandbox-image
   ```
3. Turn agents on (`NON_AGENTIC=FALSE` in `.env`). macOS only: on Linux, edit the line in `.env` by hand.
   ```bash
   make agentic-on
   ```
4. Download k3d, helm and kubectl into `.tools/bin` (checksum-verified).
   ```bash
   make oce-tools
   ```
5. Clone OCE at the pinned commit into `.data/oce/src` and build `occ` (needs Go).
   ```bash
   make oce-src
   ```
6. Start OCE. The first run builds images and takes about 15–20 minutes. It then runs `make oce-key`, which
   writes `OCC_URL` and `OCC_API_KEY` into `.env` without printing them.
   ```bash
   make oce-up
   ```
7. Check the Console, the admin sign-in and the API key (prints only ok/FAIL).
   ```bash
   make oce-check
   ```
8. Print the Console URL, the CA file and the admin password file.
   ```bash
   make oce-console
   ```
9. Set `OCE_CONSOLE_URL` in `.env` to the printed origin without `/console/`
   (locally `https://console.occ-dev-doublea.oce.localhost:8443`). Trust `.data/oce/state/browser-ca.crt` in the
   browser only to open the Console yourself; app users never need it.
   Also set `EMBEDDINGS_PROVIDER=openai` in `.env` (`.env.example` has `none`): vector search then uses the
   workspace OpenAI key saved in step 11. With `none`, search runs without the vector part.
10. Restart work-svc, context-svc and oce-svc: Ctrl-C each, then `make work`, `make context`, `make oce` again
    (each in its own terminal). `--reload` does not re-read `.env`.
11. In the app, as a workspace admin, open `/organization`: save the OpenAI key, enable models, and (optional) save
    the GitHub App ([section 8](#8-in-app-settings-not-env)). Then Agents → "+ New agent".

| Goal | Command |
|---|---|
| Pause OCE (data kept) | `make oce-down` |
| Start OCE again | `make oce-up` |
| Agents off and pause OCE | `make agentic-off`, then restart the three services |
| Stop infra (volumes kept) | `make infra-down` |
| Delete the OCE cluster and `.data/oce/state` (permanent) | `make oce-destroy CONFIRM=1`. Ask the owner first. |

Never run `docker compose down -v`, `docker volume rm` or `docker volume prune`: the volumes hold the dev data.
The OCE bootstrap key expires 30 days after registration. Renewal: `OCC_KEY_FILE=FILE make oce-key`
(see oce.md "Run it locally"; getting the new key is still an open item). Restart oce-svc after any new key.

## 5. Path C: Azure AKS (parked)

Not built yet. `k8s/` holds old phase-1 manifests and is parked: its env names no longer match the code.
Do not deploy from it as it is. The plan (per-service manifests, F5 ingress, Terraform on Azure) is in
[specs/deploy.md](specs/deploy.md) and [docs-site/content/docs/config/aks.mdx](docs-site/content/docs/config/aks.mdx).
OCE per environment: [specs/deploy.md](specs/deploy.md#openclaw-enterprise-by-environment-r88).

## 6. Configuration reference

All values live in the repo-root `.env` (git-ignored). [.env.example](.env.example) lists every key.
"Secret" means: keep it in `.env` only, never in git, logs or chat. A missing key uses the code default.

### Shared by the Python services

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `NON_AGENTIC` | TRUE when unset | no | no | The one switch ([section 7](#7-non_agentic)). `1/true/yes/on` = TRUE, anything else = FALSE. |
| `SERVICE_RPC_TOKEN` | empty (off) | outside local dev | yes | Header `x-service-token` on internal `/rpc` calls. work-svc refuses to start without 32+ chars unless `DOUBLEA_DEV=TRUE` and `PUBLIC_URL` is local. |
| `REDIS_HOST` / `REDIS_PORT` | 127.0.0.1 / 6389 | no | no | Redis. |
| `MINIO_HOST` / `MINIO_PORT` | 127.0.0.1 / 9100 | no | no | MinIO (work-svc, context-svc). |
| `MINIO_ACCESS_KEY` | `doublea` in example | yes | no | MinIO user. |
| `MINIO_SECRET_KEY` | made by `make env` | yes | yes | MinIO password. |
| `WORK_SVC_URL` | http://127.0.0.1:8100 | no | no | Where context-svc and oce-svc find work-svc. |
| `CONTEXT_SVC_URL` | http://127.0.0.1:8101 | no | no | Where work-svc and oce-svc find context-svc. |
| `OPENAI_API_KEY` | empty | no | yes | Dev fallback only. The workspace key in Organization settings wins. |
| `OPENAI_BASE_URL` | empty = api.openai.com/v1 | no | no | Fallback base URL. |
| `OPENAI_MODELS` | work-svc: empty; oce-svc: `gpt-5.6-terra` | no | no | Fallback models, `id[:effort],...`. |
| `GITHUB_API_URL` | https://api.github.com | no | no | GitHub API base (work-svc, context-svc). |

### work-svc

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `PG_HOST`, `PG_PORT`, `PG_USER`, `PG_DB` | 127.0.0.1, 5442, doublea, doublea | no | no | Postgres. |
| `PG_PASSWORD` | made by `make env` | yes | yes | Postgres password (also sets the container's password on first start). |
| `DATABASE_URL` | unset | no | yes | Full URL instead of `PG_*`. |
| `JWT_SECRET` | built-in dev value | yes | yes | Signs access tokens and agent run tokens. `make env` fills it; outside local dev work-svc needs 32+ random chars and refuses the built-in value. |
| `DOUBLEA_DEV` | `FALSE` | local dev only | no | `TRUE` (set by `make env`) allows the dev defaults above on a local `PUBLIC_URL` (loopback or `*.localhost`). Never set it in a deployment. |
| `JWT_ISSUER`, `ACCESS_TOKEN_MINUTES`, `ROLE_SELECTION_MINUTES` | doublea-work-svc, 480, 5 | no | no | Token settings. |
| `AUTH_PROVIDERS` | local | no | no | `local`, or `local,entra` once the `ENTRA_*` values are set. |
| `PUBLIC_URL` | http://doublea.localhost:8080 | no | no | The app's URL through the ingress. |
| `CONTEXT_SYNC` | true | no | no | Push work events to context-svc. |
| `SECRETS_KEY` | unset | yes, for Organization settings | yes | Fernet key that encrypts workspace secrets. `make env` fills it once and never replaces it. |
| `OCE_SVC_URL` | http://127.0.0.1:8102 | no | no | Where oce-svc is. |
| `OPENAI_TRANSCRIBE_MODEL`, `OPENAI_REALTIME_MODEL` | gpt-transcribe, gpt-realtime-2.1 | no | no | Voice models. |
| `MINIO_BUCKET` | doublea-attachments | no | no | Attachment bucket. |
| `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID` | empty | for Entra | no | Microsoft Entra ID app. Tenant id must be a GUID. |
| `ENTRA_CLIENT_SECRET` | empty | for Entra | yes | Entra client secret. |
| `ENTRA_AUTHORITY` | https://login.microsoftonline.com | no | no | Entra authority. |
| `ENTRA_REDIRECT_BASE` | `PUBLIC_URL`; example: http://localhost:8080 | no | no | Register `http://localhost:8080/api/v1/auth/entra/callback`. |
| `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` | unset | no | no | GitHub App fallback when a workspace saved none. |
| `GITHUB_APP_PRIVATE_KEY_PATH` | unset | no | path to a secret | PEM file outside git, as an absolute path (for example `/abs/path/to/DoubleA/.data/secrets/<file>.pem`, git-ignored). work-svc runs in `services/work-svc`, so a relative path is not found and the fallback is silently off. |
| `SEED_PASSWORD` | made by `make env` | for `make seed` | yes | Shared password of the seed users. |
| `SEED_DUAL_EMAIL`, `SEED_OWNER_EMAIL`, `SEED_MEMBER_EMAIL`, `SEED_GUEST_EMAIL` | `*@doublea.test` in example | for `make seed` | no | Seed user emails. |

### context-svc

Settings come from `services/context-svc/graph/context-graph.yaml`, which expands `${VAR:-default}`.

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `NEO4J_URI` | bolt://127.0.0.1:7697 | no | no | Neo4j. Does not follow `NEO4J_BOLT_PORT`: change both. |
| `NEO4J_PASSWORD` | made by `make env` | yes | yes | Password of user `neo4j`. |
| `CONTEXT_GRAPH_DIR` | services/context-svc/graph | no | no | Graph config and ontology. Absolute, or relative to `services/context-svc`. Never set it empty. |
| `REPO_LOCAL_ROOTS` | empty | no | no | Dev only: comma-separated folders a repository may point at. |
| `REPO_CACHE_DIR` | .cache/repos (under services/context-svc) | no | no | Repository snapshot cache. |
| `CODE_BUCKET` | doublea-code | no | no | MinIO bucket for code blobs. |
| `EMBEDDINGS_PROVIDER` | code: `openai`; `.env.example`: `none` | no | no | `openai` uses the workspace key from work-svc; `none` = off. Also off when `NON_AGENTIC=TRUE`. |

context-svc never reads an OpenAI key or GitHub key from `.env`: it asks work-svc over JSON-RPC.

### oce-svc

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `PG_HOST`, `PG_PORT`, `PG_DB` | as work-svc | no | no | Same Postgres. |
| `OCE_PG_USER` | oce | no | no | Own role, schema `oce`. |
| `OCE_PG_PASSWORD` | made by `make env` | yes (agentic) | yes | Password of that role. |
| `OCE_DATABASE_URL` | unset | no | yes | Full URL override. |
| `OCC_URL` | empty (OCE off) | yes (agentic) | no | OCC API, locally http://127.0.0.1:3000. Written by `make oce-key`. |
| `OCC_API_KEY` | empty | yes (agentic) | yes | OCC service key. Written by `make oce-key`. Read once at start. |
| `OCE_CONSOLE_URL` | empty = `OCC_URL` | no | no | Console origin for links in the app. |
| `OCE_MAX_RUNNING_AGENTS` | 2 | no | no | Agent pods at once (each asks 2560Mi). |
| `OCE_AGENT_IDLE_S` (old: `OCE_VARIANT_IDLE_S`) | 1800 | no | no | Stop an unused Agent after this. |
| `OCE_DEPLOY_WAIT_S`, `OCE_DEPLOY_TIMEOUT_S` | 300, 900 | no | no | Wait for a slot and deploy; deploy failure. |
| `OCE_CHAT_HISTORY` | label | no | no | `label` (OCC keeps the session) or `replay`. |
| `OCE_RECONCILE_S` | 600 | no | no | Full resync of every workspace into OCE. |
| `SANDBOX_IMAGE` | doublea-sandbox:0.177.4 | no | no | Codex image. Change together with `CODEX_VERSION`. |
| `OCE_RUNS_DIR` | .data/oce-runs | no | no | Per-run folders (repo-relative). |
| `OCE_MCP_URL` | http://host.docker.internal:8102/mcp | no | no | How Codex in the sandbox reaches oce-svc. |
| `SANDBOX_CPUS`, `SANDBOX_MEMORY`, `SANDBOX_SECCOMP` | 2, 4g, infra/local/sandbox/seccomp.json | no | no | Sandbox limits. |
| `CODEX_CMD` | unset | no | no | JSON list that replaces the sandbox command. |
| `OCE_WORKERS`, `MAX_RUNS_PER_WORKSPACE` | 4, 4 | no | no | Scheduler. At least 9 workers start with the default limits. |
| `OCE_ADMIN_KEY`, `OCE_BOOTSTRAP_FILE`, `OCE_EGRESS_ALLOW_HOSTS` | filled by `make env`, empty, empty | no | first: yes | oce-svc's `/v1` for other projects: [all its settings](services/oce-svc/docs/OCE-API.md#settings). |
| `APPROVAL_TIMEOUT_S`, `RUN_TOKEN_TTL_S` | 900, 1800 | no | no | Approval wait; Redis TTL of run secrets. |

### frontend

The frontend has no `.env` and no `VITE_*` variables. It reads `GET /api/v1/config` at run time.

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `API_URL` | http://127.0.0.1:8100 | no | no | Vite proxy target for `/api` (shell env, dev only). |
| `GIT_SHA` | unset | no | no | Docker build arg: version shown in the app. |
| `WORK_SVC_UPSTREAM` | work-svc:8100 | no | no | Production nginx image only (`frontend/Dockerfile`). |

`make openapi` (`npm run api:sync`) regenerates `frontend/src/api/gen` from work-svc. It needs uv, `.env` and pnpm.

### docs-site

No env vars. Port 4000 is fixed (`docs-site/scripts/dev.mjs`). Needs Node 22.18+ and pnpm 10.18.1.
`make docs` puts nvm's Node `v$(cat docs-site/.nvmrc)` first on PATH when it is installed.

### Compose, infra and OCE scripts

Compose reads `.env` only for interpolation (`docker compose --env-file .env`). No `env_file:` goes into containers.

| Variable | Default | Required | Secret | Meaning |
|---|---|---|---|---|
| `PG_USER`, `PG_DB`, `PG_PORT` | doublea, doublea, 5442 | yes | no | Postgres container and host port. |
| `PG_PASSWORD`, `NEO4J_PASSWORD`, `MINIO_SECRET_KEY` | made by `make env` | yes | yes | Container passwords. Postgres and Neo4j keep the value from their first start. |
| `REDIS_PORT` | 6389 | no | no | Redis host port. |
| `NEO4J_HTTP_PORT`, `NEO4J_BOLT_PORT` | 7484, 7697 | no | no | Neo4j host ports. |
| `MINIO_PORT`, `MINIO_CONSOLE_PORT` | 9100, 9101 | no | no | MinIO host ports. |
| `INGRESS_PORT` | 8080 | no | no | Ingress host port. Keep 8080: `PUBLIC_URL` and Entra use it. |
| `INGRESS_WORK_PORT`, `INGRESS_VITE_PORT` | 8100, 5173 | no | no | Host ports nginx forwards to. |
| `CODEX_VERSION` | 0.177.4 | no | no | npm `@openai/codex` version and sandbox image tag. |
| `OCE_API_PORT`, `OCE_BROWSER_PORT`, `OCE_K8S_API_PORT` | 3000, 8443, 6443 | no | no | OCE ports, fixed when the cluster is made. |
| `OCE_K3D_DNS_RESOLVER` | empty = 1.1.1.1 on macOS | no | no | DNS for the k3d node. |
| `OCE_CODEX_VERIFICATION_MODE` | empty | no | no | Only if OCE's Codex probe fails: `danger-full-access`. |
| `OCE_CLUSTER`, `OCE_STARTUP_TIMEOUT_S` | occ-dev-doublea, 1800 | no | no | `make oce-up` options. |

One-shot shell overrides (not read from `.env`): `OCC_KEY_FILE` (`make oce-key`), `OCE_REPO` and `OCE_COMMIT`
(`make oce-src`), `K3D_VERSION`, `HELM_VERSION`, `KUBECTL_VERSION` (`make oce-tools`).

## 7. NON_AGENTIC

| Value | Result |
|---|---|
| `TRUE` (or unset) | Plain Linear-like app. Agentic routes answer 403. The UI hides every agent button, the Agents page and the chat sidebar. oce-svc starts no workers. context-svc turns off embeddings and agent reads. `make oce-up` refuses. |
| `FALSE` | Agents on. Chat and plan runs need OCE ([Path B](#4-path-b-agentic-mode-sandbox-image--openclaw-enterprise-on-k3d)). |

After a change in `.env` (by hand, or `make agentic-on` / `make agentic-off`):
- Restart work-svc, context-svc and oce-svc. Each reads `.env` once at start; `--reload` watches code only.
- The frontend needs no restart: reload the page. It reads `GET /api/v1/config` at run time.
- Infra and ingress need nothing.

A `NON_AGENTIC` exported in your shell wins over `.env`. Check with `env | grep NON_AGENTIC`.
Spec: [specs/feature-flags.md](specs/feature-flags.md).

## 8. In-app settings (not env)

Open `/organization` (Organization settings) as a workspace admin, for example the `SEED_DUAL_EMAIL` user.

| Setting | Fields | When |
|---|---|---|
| OpenAI | Base URL, API key (checked by listing models); then enabled models, efforts, default | Only with `NON_AGENTIC=FALSE` |
| GitHub App | App ID, Installation ID, private key (PEM) | Both modes (repository sync and code runs) |

- Values are stored encrypted (Fernet) in Postgres with `SECRETS_KEY`. Responses show only a short hint.
- No `SECRETS_KEY`: saving returns 503. A changed `SECRETS_KEY`: old values cannot be read; save them again.
- `.env` fallbacks, used only when the workspace saved nothing: `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODELS`
  (work-svc, oce-svc) and `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`, `GITHUB_APP_PRIVATE_KEY_PATH` (work-svc).
- oce-svc copies the workspace OpenAI key into OCE as Credential Source `openai`. Never type it into OCE.

## 9. Current local setup (snapshot 2026-12-17)

This is a snapshot of the owner's Mac on 2026-12-17, for reference only. It is not a requirement and will go stale.

| Part | State |
|---|---|
| Infra | `doublea-postgres` and `doublea-redis` healthy; `doublea-neo4j`, `doublea-minio`, `doublea-ingress` up. Ports as in section 1. |
| OCE | k3d cluster `occ-dev-doublea` up. OCC `/healthz` on :3000 answered 200. Console on :8443. |
| work-svc, context-svc, oce-svc | One copy each on 127.0.0.1:8100 / 8101 / 8102, started with `make work` / `make context` / `make oce`. |
| Mode | `NON_AGENTIC=FALSE` on the 5173 stack: `/api/v1/config` gave `non_agentic: false`, `auth_providers: ["local"]`; oce-svc `/healthz` gave `non_agentic: false`. |
| Frontend | Vite started with plain `npm run dev`, so it listened on `[::1]:5173` only. http://localhost:5173 worked, but the ingress answered 502 for `/`. Use `make frontend` (binds 127.0.0.1). |
| Docs | Docs site on :4000 (Node 24.18.0). |
| Temporary stacks | None at snapshot time: no second work-svc or oce-svc, nothing on 8110. |
| `.env` | `SECRETS_KEY`, `OCC_URL`, `OCC_API_KEY`, `OCE_CONSOLE_URL` and the GitHub App fallback set (PEM under git-ignored `.data/secrets/`). `OPENAI_API_KEY` empty: the key belongs in Organization settings. `SERVICE_RPC_TOKEN` unset. About 29 newer example keys missing, so code defaults apply (for example no `EMBEDDINGS_PROVIDER` line, so `openai`). `OPENCLAW_GATEWAY_TOKEN` still present but unused. |
| Note | work-svc was started before the last `.env` change; oce-svc and context-svc after it. `OCC_URL`, `OCC_API_KEY` and `OCE_CONSOLE_URL` are read by oce-svc only. Restart work-svc if a change touches one of its variables (section 6). |

## 10. Health checks and troubleshooting

Each line is independent. Expected result in the comment.

```bash
make infra-ps                                                   # postgres and redis "(healthy)"
docker exec doublea-postgres pg_isready -h 127.0.0.1            # accepting connections (TCP)
docker exec doublea-redis redis-cli ping                        # PONG
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:7484/  # 200 (Neo4j)
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9100/minio/health/live  # 200
curl -s http://127.0.0.1:8100/healthz                           # {"ok":true}
curl -s http://127.0.0.1:8100/api/v1/config                     # "non_agentic" matches .env
curl -s http://127.0.0.1:8101/healthz                           # "neo4j":"ok"
curl -s http://127.0.0.1:8102/healthz                           # "non_agentic" matches .env
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5173/  # 200 (Vite on IPv4)
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: doublea.localhost' http://127.0.0.1:8080/  # 200
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: doublea.localhost' http://127.0.0.1:8080/api/v1/config  # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/healthz  # 200 (agentic mode only)
make oce-check                                                  # all ok (agentic mode only)
```

When signed in, `GET /api/v1/agentic/status` (agentic mode) shows OCE health, slots and agents.

| Symptom | Cause | Fix |
|---|---|---|
| Signed-in API calls (and the role picker) fail with 500 | Redis is down (tokens are checked in Redis) | `make infra-up`; check `redis-cli ping`. |
| context-svc `/healthz` shows `neo4j: down` | Neo4j still starting, or wrong `NEO4J_URI` / `NEO4J_PASSWORD` | Wait, check the values, restart context-svc (it sets up the graph at start). |
| context-svc logged `Neo4j not ready` at start (`/healthz` may say `ok` later) | It started before Neo4j: work sync, embeddings and document loops did not start | Restart context-svc once Neo4j answers (Path A step 9). |
| `make migrate` fails with connection refused right after `make infra-up` | Postgres still starting | Run the wait in Path A step 6, then retry. |
| `make setup`: no download found for Python 3.15.2 | uv too old to know that Python | Upgrade uv to 0.13.8 or newer (a global tool: ask first). |
| Postgres or Neo4j refuse the password | `.env` was remade after the volumes were created; they keep the password from their first start | Restore the old `.env`. Never delete volumes to "fix" it. |
| oce-svc stops at start: "database not reachable" | `oce` role or schema missing | `make oce-migrate` (runs `oce-db` first). |
| work-svc exits with "refusing to start (DOUBLEA_DEV is not TRUE)" | `.env` from before this check, or a deploy without secrets | Local: `make env` (adds `DOUBLEA_DEV=TRUE`), restart work-svc. Deploy: set `JWT_SECRET` and `SERVICE_RPC_TOKEN` (32+ random chars each). |
| Saving Organization settings returns 503 | `SECRETS_KEY` not set | Run `make env`, restart work-svc. |
| "secret cannot be decrypted (SECRETS_KEY changed?)" | `SECRETS_KEY` changed | Restore it, or save the settings again. |
| Agent buttons missing, or agentic routes 403 | Running process has `NON_AGENTIC=TRUE` | Compare `/api/v1/config` with `.env` and your shell; restart the three services. |
| `make oce-up` refuses | `NON_AGENTIC` is TRUE | `make agentic-on` (or edit `.env`). |
| "OpenClaw Enterprise is not configured" | `OCC_URL` / `OCC_API_KEY` missing in oce-svc | `make oce-key`, then restart oce-svc. |
| "OpenClaw Enterprise is not reachable", or "+ New agent" gives 503 | OCE or oce-svc is down | `make oce-up`; start `make oce`. |
| Runs fail: "no credits left", `RUNTIME_MODEL_PROBE_FAILED` / `billing` | The OpenAI account behind the key has no credits (429 `insufficient_quota`) | Add credits at platform.openai.com, or save a key from an account with credits. |
| Ingress gives 502 for `doublea.localhost` | Vite bound `[::1]` only, or work-svc is down | Start Vite with `make frontend`; start work-svc. |
| Vite exits: port 5173 in use | Another Vite is running (`strictPort`) | Stop the other one. |
| `npm run api:check` fails, or the UI and API disagree | Stale `frontend/openapi/work-svc.json` or generated client | `make openapi` (= `npm run api:sync`; needs pnpm). |
| `make seed` fails with a `KeyError: 'SEED_...'` | Seed lines missing in `.env` | Copy the `SEED_*` lines from `.env.example`, set `SEED_PASSWORD`. |
| `doublea.localhost` does not resolve (Safari, old curl) | No `*.localhost` support | Use `curl -H 'Host: doublea.localhost' http://127.0.0.1:8080/`, or add a hosts line (system file: ask first). |
| `make docs` fails on the Node version | Node below 22.18 | Use Node 24.18.0 (nvm). |

Linux notes: the ingress and the Codex sandbox reach host services through
`host.docker.internal`; with services bound to 127.0.0.1 they cannot be reached there. For the sandbox run `make oce OCE_HOST=172.17.0.1`.

## 11. Prompt for Codex

Codex's default `workspace-write` sandbox blocks the network and the Docker socket, so `make setup` and
`make infra-up` fail inside it. Start Codex so it can ask to leave the sandbox and approve those steps
(`codex -a on-request`), or start it with `codex -s danger-full-access` if you accept that (tested flags: codex-cli
0.160.0). Then paste this at the repo root.

```text
You are working in the DoubleA repository (this folder). Set it up and run it locally.
This is a setup task: do not edit tracked files (code, docs, specs, aidlc-docs), and skip AGENTS.md's AI-DLC
"after work" steps. If SETUP.md and the code disagree, the code wins; report where instead of fixing it.

Read first: AGENTS.md, then SETUP.md. Follow SETUP.md "Path A: local dev".

Hard rules (from AGENTS.md):
- Create, edit and delete files only inside this folder. Expected side effects outside it are fine: the uv and npm
  caches, Docker images and the doublea_* Docker volumes.
- If the sandbox blocks the network or Docker, ask me to approve the step. Do not report Docker or a tool as missing.
- Never delete Docker volumes: no `docker compose down -v`, `docker volume rm`, `docker volume prune`,
  `docker system prune`. Never run `make oce-destroy`.
- Never commit secrets. Never print, log or repeat a secret value (.env values, .data/, keys, passwords, PEM files).
  Refer to secrets by variable name only.
- Ask me before installing any global tool (brew, npm -g, pipx, pnpm, go, uv, ...). Report what is missing instead.
- Never overwrite or delete an existing .env. `make env` keeps it.

Steps:
1. Check the prerequisites in SETUP.md section 2 (docker, uv 0.13.8+, node, npm, pnpm, openssl, make).
   Report versions.
2. Run `make env`.
3. Run `UV_PYTHON_INSTALL_BIN=0 make setup`.
4. Check SECRETS_KEY with SETUP.md Path A step 4 (`make env` fills it).
5. No OpenAI key is needed for Path A: do not ask for one. Leave NON_AGENTIC as it is unless I say so.
6. Run `make infra-up`, then the Postgres wait in Path A step 6. Go on only when it prints "accepting connections".
7. Run `make migrate`, then `make seed`.
8. Run the Neo4j wait in Path A step 9. Go on only when it prints 200.
9. If 8100, 8101 or 5173 already answers, do not start a second copy and do not stop the running one: report it.
   Otherwise start the services in the background, each with a log in the git-ignored .data/logs/:
     mkdir -p .data/logs
     nohup make work     > .data/logs/work.log 2>&1 &
     nohup make context  > .data/logs/context.log 2>&1 &
     nohup make frontend > .data/logs/frontend.log 2>&1 &
   (and `nohup make oce > .data/logs/oce.log 2>&1 &` if NON_AGENTIC=FALSE). If your shell stops background
   processes when a command ends, ask me to run them in three terminals instead.
10. Wait until http://127.0.0.1:8100/healthz and http://127.0.0.1:8101/healthz answer. .data/logs/context.log must
    have "graph schema:". If it has "Neo4j not ready", stop that context-svc (only if you started it:
    `pkill -f 'uvicorn app.main:app --reload --port 8101'`) and start it again as in step 9.
11. Run every health check in SETUP.md section 10 that applies. For a failure, use the troubleshooting table.
12. Report: a table of each check and its result, the URLs to open, and which .env variables hold the login
    (SEED_DUAL_EMAIL, SEED_PASSWORD). Do not show their values.

Only if I ask for agentic mode: follow SETUP.md "Path B" step by step and ask me before `make oce-up` (it needs
about 12 GB of Docker memory and 15-20 minutes; run it like the services: nohup, log in .data/logs/oce-up.log).
After Path B step 10, ask me to save the OpenAI key in the app at /organization. Never ask me to paste a key into
chat or put it on a command line.
```
