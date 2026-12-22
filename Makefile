# DoubleA — local dev. No Kubernetes (k8s/ is parked, see specs/deploy.md), except OpenClaw Enterprise on k3d (R88).
# Python lives in .tools/python (repo-local, made by uv); one .venv for all services.
export UV_PYTHON_INSTALL_DIR := $(CURDIR)/.tools/python
COMPOSE := docker compose --env-file .env -f infra/local/compose.yaml
SVC_RUN := uv run --env-file ../../.env   # run from a service folder
WORK := cd services/work-svc &&

.PHONY: env infra-up infra-down infra-ps setup migrate migrate-new seed test test-graph work context oce frontend \
        agentic-on agentic-off oce-db oce-migrate oce-migrate-new sandbox-image ingress-up \
        oce-tools oce-src oce-up oce-key oce-down oce-destroy oce-console oce-pods oce-check \
        oce-svc-image oce-k8s oce-one oce-setup oce-try oce-itest oce-api-doc \
        openapi fmt lint check lines docs docs-build docs-check

env:
	./scripts/dev-env.sh

infra-up: env
	$(COMPOSE) up -d

# Stops containers. Volumes are kept (never add -v).
infra-down:
	$(COMPOSE) stop

infra-ps:
	$(COMPOSE) ps

setup: env
	uv python install 3.15.2
	uv sync --all-packages --python 3.15.2
	cd frontend && npm install --no-fund --no-audit

migrate:
	$(WORK) $(SVC_RUN) alembic upgrade head

# make migrate-new m="add cycles"
migrate-new:
	$(WORK) $(SVC_RUN) alembic revision --autogenerate -m "$(m)"

seed:
	$(WORK) $(SVC_RUN) python -m app.seed

work:
	$(WORK) $(SVC_RUN) uvicorn app.main:app --reload --port 8100 --timeout-graceful-shutdown 2

context:
	cd services/context-svc && $(SVC_RUN) uvicorn app.main:app --reload --port 8101

# Linux: sandboxes reach the host through Docker's bridge, so `make oce OCE_HOST=172.17.0.1` (or another address).
OCE_HOST ?= 127.0.0.1
oce:
	cd services/oce-svc && $(SVC_RUN) uvicorn app.main:app --reload --host $(OCE_HOST) --port 8102 --timeout-graceful-shutdown 2

# --host 127.0.0.1: the ingress container reaches host ports over IPv4 only (Vite's default is [::1] on macOS).
frontend:
	cd frontend && npm run dev -- --host 127.0.0.1

# Regenerate the TS client types from work-svc's OpenAPI.
# Refresh frontend/openapi/work-svc.json from work-svc's app, then regenerate frontend/src/api/gen (Hey API).
openapi:
	cd frontend && npm run api:sync

# ---------- agentic: oce-svc (services/oce-svc/docs/); chat runs: OpenClaw Enterprise (R88) ----------
OCE := cd services/oce-svc &&

oce-db: env
	./scripts/oce-db.sh

oce-migrate: oce-db
	$(OCE) $(SVC_RUN) alembic upgrade head

# make oce-migrate-new m="add schedules"
oce-migrate-new:
	$(OCE) $(SVC_RUN) alembic revision --autogenerate -m "$(m)"

# Code sandbox image: one container per Codex run (R54). Codex comes from npm @openai/codex@CODEX_VERSION (R88).
sandbox-image: env
	$(if $(PLATFORM),DOCKER_DEFAULT_PLATFORM=$(PLATFORM)) $(COMPOSE) --profile sandbox build sandbox

# Local ingress (R41), also started by infra-up: the app on one port.
ingress-up: env
	$(COMPOSE) up -d ingress
	@echo "App: http://doublea.localhost:8080"

# OpenClaw Enterprise on a local k3d cluster (R88; services/oce-svc/docs/oce.md). Tools and source stay in the
# git-ignored .tools/bin and .data/oce: nothing is installed globally, ~/.kube/config is untouched.
OCE_STATE := $(CURDIR)/.data/oce/state
OCE_PATH := PATH=$(CURDIR)/.tools/bin:$$PATH

oce-tools:
	./scripts/oce-tools.sh

oce-src:
	./scripts/oce-src.sh

oce-up: env
	./scripts/oce-up.sh

oce-key: env
	./scripts/oce-key.sh

# Pause the cluster; data is kept. `make oce-up` starts it again.
oce-down:
	./scripts/oce-down.sh

# Permanent: OCE's own cleanup. Deletes only the OCE k3d cluster, its image volume and .data/oce/state.
oce-destroy:
	@test "$(CONFIRM)" = 1 || { echo "deletes the OCE cluster and its data: make oce-destroy CONFIRM=1"; exit 1; }
	cd .data/oce/src && $(OCE_PATH) OCC_DEVELOPMENT_COMPUTE_DRIVER=kubernetes OCC_DEVELOPMENT_SANDBOX_DRIVER=none \
	  OCC_DEVELOPMENT_STATE_DIRECTORY=$(OCE_STATE) ./bin/occ dev down

oce-console:
	@python3 -I -c 'import json,sys; print("Console:", json.load(open(sys.argv[1]))["browserOrigin"] + "/console/")' \
	  $(OCE_STATE)/state.json 2>/dev/null || echo "Console: not set up yet, run make oce-up"
	@echo "Trust the CA first: $(OCE_STATE)/browser-ca.crt"
	@echo "Sign in: admin@development.openclaw.invalid, password in $(OCE_STATE)/initial-admin-password"

oce-pods:
	.tools/bin/kubectl --kubeconfig $(OCE_STATE)/kubeconfig get pods -A

# Console over HTTPS, admin password sign-in (then sign-out), OCC API with OCC_API_KEY. Prints no secrets.
oce-check:
	./scripts/oce-check.sh

# ---------- oce-svc for other projects, on any Kubernetes (R91; services/oce-svc/docs/OCE-API.md) ----------
# make oce-svc-image IMAGE=registry.example.com/oce-svc:1 PLATFORM=linux/amd64   (push it yourself)
IMAGE ?= doublea/oce-svc:r91
oce-svc-image:
	docker build $(if $(PLATFORM),--platform $(PLATFORM)) -f services/oce-svc/Dockerfile -t $(IMAGE) .

# make oce-k8s CMD=up|upgrade|check|key|ca|render — inputs: oce-k8s.env (git-ignored) or the environment
CMD ?= help
oce-k8s:
	@uv run --no-project --python 3.15.2 python scripts/oce_k8s $(CMD)

# The same on this one computer, in a cluster of its own (k3d): make oce-one CMD=up|upgrade|check|key|ca|stop|start|delete
oce-one:
	@CONFIRM="$(CONFIRM)" ./scripts/oce-one.sh $(CMD)

# oce-svc without Kubernetes and without the rest of DoubleA: tasks only, no `ask`. Then `make oce`.
oce-setup: agentic-on
	$(COMPOSE) up -d --wait postgres redis
	uv python install 3.15.2
	uv sync --inexact --package oce-svc --python 3.15.2
	$(MAKE) --no-print-directory oce-migrate sandbox-image

# Try an installation through its API: make oce-try URL=http://127.0.0.1:8102/v1 ADMIN=<OCE_ADMIN_KEY>
# Without ADMIN: the key of `make oce-one`, else the one in .env.
oce-try:
	@URL="$(or $(URL),http://127.0.0.1:8102/v1)" ADMIN="$${ADMIN:-$$(cat .data/oce-one/admin-key 2>/dev/null || sed -n 's/^OCE_ADMIN_KEY=//p' .env)}" \
	  python3 services/oce-svc/scripts/try_api.py

# The /v1 tests against a real service process: their own database and an empty Redis, never the dev ones.
# make oce-itest OCE_TEST_DATABASE_URL=postgresql://user:password@host/db OCE_TEST_REDIS_URL=redis://host:port
oce-itest:
	@test -n "$(OCE_TEST_DATABASE_URL)" -a -n "$(OCE_TEST_REDIS_URL)" || { echo "set OCE_TEST_DATABASE_URL and OCE_TEST_REDIS_URL"; exit 1; }
	$(OCE) NON_AGENTIC=FALSE OCE_TEST_DATABASE_URL="$(OCE_TEST_DATABASE_URL)" OCE_TEST_REDIS_URL="$(OCE_TEST_REDIS_URL)" uv run pytest -q tests/control

# Write the generated part of OCE-API.md (every call of /v1) again after a change of the API.
oce-api-doc:
	$(OCE) uv run python -m scripts.api_doc

# The one switch (R39). Restart work-svc, oce-svc and context-svc after changing it (.env is read at start).
# agentic-off also pauses OpenClaw Enterprise if its cluster exists (R88); agentic-on leaves it to `make oce-up`.
agentic-on: env
	@./scripts/agentic.sh FALSE

agentic-off: env
	@./scripts/agentic.sh TRUE
	@if [ -f $(OCE_STATE)/state.json ]; then $(MAKE) --no-print-directory oce-down; fi

fmt:
	uv run black services libs
	uv run ruff check --fix services libs
	cd frontend && npm run fmt

lint:
	uv run black --check services libs
	uv run ruff check services libs
	cd frontend && npm run lint

lines:
	uv run python scripts/check_lines.py

test: ## Cedar policy + context-svc unit tests (no db needed)
	cd services/work-svc && $(SVC_RUN) pytest -q tests
	cd services/context-svc && $(SVC_RUN) pytest -q tests --ignore tests/test_neo4j.py --ignore tests/test_live_rag.py
	cd services/oce-svc && $(SVC_RUN) pytest -q tests

test-graph: ## context-svc against the local Neo4j and Redis, incl. HNSW recall (make infra-up first)
	cd services/context-svc && $(SVC_RUN) pytest -q tests/test_neo4j.py tests/test_live_rag.py

check: lint lines test
	cd frontend && npm run typecheck

# ---------- docs site (docs-site/, R67, specs/docs-site.md) ----------
# Fumadocs + Next.js on :4000, pnpm. Needs Node >= 22.18: uses nvm's Node from docs-site/.nvmrc when installed.
DOCS_NODE_BIN := $(firstword $(wildcard $(HOME)/.nvm/versions/node/v$(shell cat docs-site/.nvmrc 2>/dev/null)/bin))
PNPM := $(firstword $(shell command -v pnpm) $(wildcard $(HOME)/.nvm/versions/node/*/bin/pnpm))
DOCS := cd docs-site && export PATH="$(DOCS_NODE_BIN):$$PATH" && $(PNPM) install --frozen-lockfile --prefer-offline &&

docs:
	$(DOCS) $(PNPM) dev

docs-build: ## static site → docs-site/out (nginx later)
	$(DOCS) $(PNPM) build

docs-check: ## docs:check (OpenAPI + RPC drift, file links) + typecheck + lint
	$(DOCS) $(PNPM) check
