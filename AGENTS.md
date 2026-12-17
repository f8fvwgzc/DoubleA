# AGENTS.md — read me first

Rules for any AI agent (Claude Code, Codex, …) working in this repo.
Keep this file short. Details live in the files it links.

## Start here
1. [index.md](index.md) — map of every doc.
2. [aidlc-docs/aidlc-state.md](aidlc-docs/aidlc-state.md) — where the work stands now.
3. [spec.md](spec.md) — what DoubleA is.
4. The spec for the part you touch, in [specs/](specs/).
5. [SETUP.md](SETUP.md) — configure and run everything (local dev, agentic mode, env vars, health checks).

## Hard rules
- Work only inside this folder. Never delete Docker volumes or anything outside it.
- Ask before installing global tools (brew, npm -g, pipx, …).
- Never commit secrets. The OpenAI key comes from the user at run time (`.env`, git-ignored).
- Dev runs **locally**, not on Kubernetes: infra in Docker Compose, each service with `uv`/`npm`.
  See [specs/local-dev.md](specs/local-dev.md). `k8s/` is parked for later.
- `frontend/src/components/ui/` is the shadcn layer: do not edit it.
  Build on it in `frontend/src/components/custom/`. See [specs/frontend.md](specs/frontend.md).
- Schema changes go through Alembic migrations only (`make migrate-new m="..."`).
- `NON_AGENTIC=TRUE` must hide every agentic button, route, data and the chat sidebar.
- Keep replies to the user short and simple.

## AI-DLC workflow
We follow AI-DLC (Inception → Construction → Operations).
- Before work: read `aidlc-docs/aidlc-state.md`, then the active plan in `aidlc-docs/construction/plans/`.
- After work: tick the plan's checkboxes, update `aidlc-state.md`, add one line to `aidlc-docs/audit.md`.
- New requirement from the user → add it to `aidlc-docs/inception/requirements.md` first.
- A spec and the code disagree → fix one of them in the same change; never leave both.

## Commands
```
make infra-up        # Postgres+pgvector, Redis, Neo4j, MinIO (Docker Compose)
make setup           # uv venvs + npm install
make migrate         # alembic upgrade head (work-svc)
make work            # work-svc on :8100
make frontend        # Vite on :5173
make docs            # docs site on :4000 (docs-site/, pnpm)
make check           # ruff + typecheck
```
