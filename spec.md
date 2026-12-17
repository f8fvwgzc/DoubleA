# DoubleA — overview

A Linear-like project management app with an optional AI agent layer.

## Shape of the work
`Workspace → Team → Project → Issue → Task` (one issue has many tasks; no sub-issues).
Issue statuses are fixed: **Backlog, Ready, InProgress, Waiting, Hold, Done, Canceled** (new issues always start in Backlog, R85).
Priority, estimates, milestones, cycles, labels, views and comments work like Linear.

## Services
| Service | Job | Store |
|---|---|---|
| `frontend` | Vite + SolidJS + TS 7 (tsgo) + shadcn (Solid port) + TanStack Query | IndexedDB cache |
| `work-svc` | Main API (modular monolith). Auth, authz, all work data. | Postgres `work` schema |
| `context-svc` | Context graph + RAG | Neo4j CE, Postgres + pgvector |
| `oce-svc` | Agents, skills, runs: chat and plan on OpenClaw Enterprise (R88; every DoubleA agent is its own OCE Agent, R90), code on Codex; agent rules come from Cedar in work-svc | Postgres `oce` schema, Redis |

All Python services: Python 3.15, FastAPI, REST (OpenAPI) + JSON-RPC 2.0.
Details: [specs/architecture.md](specs/architecture.md).

## Users and roles
Roles: `platform_admin`, `workspace_owner`, `workspace_admin`, `member`, `guest`.
One user can hold several roles; login then asks which one to use. Agents are principals too.
Details: [specs/auth.md](specs/auth.md).

## Feature flag
`NON_AGENTIC=TRUE` turns off every agentic flow, button, data and the chat sidebar.
Details: [specs/feature-flags.md](specs/feature-flags.md).

## Phases
1. Infra (Docker Compose) — done
2. work-svc + auth — done (first pass)
3. **Frontend + 21 tables — in progress**
4. context-svc
5. oce-svc

Status lives in [aidlc-docs/aidlc-state.md](aidlc-docs/aidlc-state.md).
