# DoubleA — doc index

| File | What it holds |
|---|---|
| [AGENTS.md](AGENTS.md) | Rules for AI agents. Read first. |
| [README.md](README.md) | What DoubleA is, quick start, where to read next. |
| [SETUP.md](SETUP.md) | Set up, configure and run everything: local dev, agentic mode (OCE), env vars, health checks, Codex prompt. |
| [.claude/skills/](.claude/skills/SOURCES.md) | Ten third-party UI skills for agents (ui-skills.com), each made to follow AGENTS.md. |
| [spec.md](spec.md) | Product overview, services, phases. |
| **specs/** | |
| [specs/architecture.md](specs/architecture.md) | Services, ports, how they talk. |
| [specs/local-dev.md](specs/local-dev.md) | Run everything locally (Docker Compose infra + uv + Vite). |
| [specs/rag-and-impact.md](specs/rag-and-impact.md) | RAG steps, Redis cache, similar work, context-impact engine, Review plan, Extended Plan, agent memory (R68–R75). |
| [specs/data-model.md](specs/data-model.md) | The 24 tables of work-svc (agents are users). |
| [specs/auth.md](specs/auth.md) | Token middleware, roles, Cedar PARC policies, agents as users, artifacts. |
| [specs/api.md](specs/api.md) | REST + JSON-RPC conventions, OpenAPI client, realtime (SSE / WebSocket). |
| [specs/frontend.md](specs/frontend.md) | Solid + shadcn layers, caching, IndexedDB, optimistic UI, tab title. |
| [specs/feature-flags.md](specs/feature-flags.md) | `NON_AGENTIC`. |
| [specs/deploy.md](specs/deploy.md) | oce-svc + OpenClaw Enterprise on any Kubernetes (R91, built). Later: the other services, Terraform on Azure. |
| [specs/work-svc.md](specs/work-svc.md) | Main API. |
| [specs/work-svc-data.md](specs/work-svc-data.md) | work-svc data layer: decisions D1–D15, schema, indexes, counters, read path, Cedar list scopes, cache, NON_AGENTIC strip, migrations (R47–R52). |
| [specs/events-outbox.md](specs/events-outbox.md) | Transactional outbox, gapless sequencer, relay roles, realtime hub, notifications observers, idempotency, partitions. |
| [specs/board-list.md](specs/board-list.md) | Kanban board and list view: one first request, watermark, ETag, sort keys, delta replay. |
| [specs/iterations.md](specs/iterations.md) | Iterations (never "cycles") and team settings: cadence planner, rollover, closing, team labels, the gear and the iterations page (R83, R84). |
| [specs/work-svc-api.md](specs/work-svc-api.md) | work-svc REST route table, operationIds, IssueCard and shared models, Cedar changes. |
| [specs/context-svc.md](specs/context-svc.md) | Knowledge graph: typed ontology, work sync, repository code graph + analysis, search, agent context. |
| [specs/oce-svc.md](specs/oce-svc.md) | Agent runtime: OpenClaw Enterprise (R88; one OCE Agent per DoubleA agent, R90) + Codex, ownership, database decision, NON_AGENTIC. |
| [specs/oce-control-api.md](specs/oce-control-api.md) | oce-svc's `/v1` for any project (R91), agents that reach people first (R92): what it must do and how it is built. |
| [services/oce-svc/docs/OCE-API.md](services/oce-svc/docs/OCE-API.md) | **The one API document for other projects**: deploy on Kubernetes, configure, ask agents, assign dependent tasks, every call with headers and payload. |
| [specs/agent-runs.md](specs/agent-runs.md) | Agent create / edit / disable flow (no built-in agents, R89; in OpenClaw Enterprise too, R90), proposals, runs, tools + Cedar, harness, prompts. |
| [specs/github-app.md](specs/github-app.md) | GitHub App per workspace: UI → work-svc, installation tokens. |
| [specs/docs-site.md](specs/docs-site.md) | Docs site: Fumadocs on :4000, EN + JA, API reference, docs:check (R67). |
| [docs-site/](docs-site/README.md) | The docs site itself (`make docs` → http://localhost:4000). Authoring guide in its README. |
| **aidlc-docs/** | |
| [aidlc-docs/aidlc-state.md](aidlc-docs/aidlc-state.md) | Current phase, stage and next step. |
| [aidlc-docs/audit.md](aidlc-docs/audit.md) | Dated log of requests and decisions. |
| [aidlc-docs/inception/requirements.md](aidlc-docs/inception/requirements.md) | All requirements from the user. |
| [aidlc-docs/construction/plans/](aidlc-docs/construction/plans/) | One checklist plan per unit of work. |
