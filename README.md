# DoubleA

DoubleA is a Linear-like project management app with an optional AI agent layer. Work is shaped as
Workspace → Team → Project → Issue → Task, with fixed statuses, priorities, estimates, milestones, iterations,
labels, views and comments. A SolidJS frontend talks to `work-svc` (the main API, auth and Cedar policies);
`context-svc` keeps a knowledge graph for search and context; `oce-svc` runs agents on OpenClaw Enterprise and Codex.
One switch, `NON_AGENTIC`, turns the whole agent layer off. Read [spec.md](spec.md) for the overview.

> **Status: work in progress.** APIs, schemas and setup steps still change. Local dev is the only supported way to
> run it; the Kubernetes and Azure deploy is planned, not built.

## Quick start

Needs Docker, uv 0.13.8+, Node.js with npm, and openssl. Full guide, env vars and troubleshooting: [SETUP.md](SETUP.md).

```bash
make env && UV_PYTHON_INSTALL_BIN=0 make setup   # .env with random dev passwords, Python venv, npm packages
# SECRETS_KEY (Fernet key for Organization settings), SETUP.md Path A step 4. Prints nothing.
grep -q '^SECRETS_KEY=.' .env || .venv/bin/python -c 'import pathlib; from cryptography.fernet import Fernet; p = pathlib.Path(".env"); keep = [l for l in p.read_text().splitlines() if l != "SECRETS_KEY="]; p.write_text("\n".join(keep + ["SECRETS_KEY=" + Fernet.generate_key().decode()]) + "\n")'
make infra-up              # Postgres, Redis, Neo4j, MinIO, ingress (Docker Compose)
# Wait for Postgres over TCP (SETUP.md Path A step 6); prints "accepting connections".
for i in $(seq 60); do docker exec doublea-postgres pg_isready -q -h 127.0.0.1 && break; sleep 2; done; docker exec doublea-postgres pg_isready -h 127.0.0.1
make migrate && make seed  # schema and dev users
make work                  # then, in other terminals: make context (once Neo4j answers on :7484), make frontend
```

Then open http://localhost:5173 and sign in with `SEED_DUAL_EMAIL` / `SEED_PASSWORD` from `.env`.

## Map

| File | What |
|---|---|
| [SETUP.md](SETUP.md) | Set up, configure and run everything (local, agentic mode, env vars, health checks). |
| [AGENTS.md](AGENTS.md) | Rules for AI agents (Claude Code, Codex) working in this repo. |
| [index.md](index.md) | Map of every doc. |
| [spec.md](spec.md) | Product overview, services, phases. |
| [specs/](specs/) | One spec per part: architecture, data model, auth, API, frontend, services, deploy. |
| [aidlc-docs/aidlc-state.md](aidlc-docs/aidlc-state.md) | Where the work stands now. |
