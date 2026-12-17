# Plan U3 — frontend + tables (with U2 rework)

## Repo and tooling
- [x] Docs: AGENTS.md, index.md, spec.md, specs/, aidlc-docs/
- [x] Rename web → frontend; Makefile for local run; k8s parked
- [x] infra/local/compose.yaml (Postgres 18+pgvector, Redis, Neo4j, MinIO) and start it
- [x] Black + Ruff (Python), Prettier + oxlint (TSX), `scripts/check_lines.py` (500 / 200)

## work-svc
- [x] `models/` package with 22 tables (agents are users, R23), each file < 500 lines
- [x] Alembic: initial migration, `make migrate`
- [x] `middleware/`: token check on every request; Cedar authz (schema + policies)
- [x] Cedar PARC rewrite (R22): Role entities, action groups, guards, per-role files, 40 tests (`make test`)
- [x] Agents as users (R23) + agent rules from Cedar (R24); oce-svc takes `rules`
- [ ] Run the agent create flow end-to-end with oce-svc + OpenClaw (needs NON_AGENTIC=FALSE and the OpenAI key)
      (superseded by R88: OpenClaw is removed; saving an agent needs only oce-svc, the prompt improver needs
      OpenClaw Enterprise, not connected yet)
- [x] `utils/` for shared helpers; lazy imports
- [x] New role set (R11) + seed: dual-role user (platform_admin + workspace_admin), team owner, member, guest
- [x] activity_log + realtime: SSE `/api/v1/stream`, WebSocket `/api/v1/ws`, `/sync?since=`
- [x] Inbox: notifications list / read / read-all
- [x] Workspace-wide issue list for the local-first cache

## frontend
- [x] Folder structure, every file ≤ 200 lines
- [x] `components/custom` layer + `config/ui.ts`
- [x] Query cache persisted to IndexedDB; optimistic issue updates
- [x] Realtime client (SSE default, WS option) patches the cache
- [x] Page title + breadcrumbs in header and browser tab
- [x] Login with role picker; switch role in user menu
- [x] Pages: My issues, Team issues (list + board), Projects, Project, Issue, Inbox, Members, Settings, Agents, platform console, 404
- [x] Run locally, test the dual-role login in the browser

## U5 follow-up: agent runs + proposals (all inside `<Agentic>`)
- [x] `npm run api:sync`; hooks in `api/queries/runs.ts` + `api/mutations/runs.ts` (runs list/get/start, control,
  messages, approvals, execute task, disable agent, agent proposals accept / reject)
- [x] Run live view: drawer on `?run=<id>` (`components/custom/runs/`), fetch SSE with Bearer, resumes with
  `Last-Event-ID` (`lib/runs/stream.ts`), every event in services/oce-svc/docs/runs.md#events (`lib/runs/log.ts`)
- [x] Stop / Pause / Resume, message box, Accept / Decline on approvals (starter or `agent.manage`)
- [x] Issue page: agent runs list; task row "Run" (agent + repository) → 202 `{run_id}` → opens the live view
- [x] Agents page: ask an agent (`POST /runs`, default orchestrator), proposals accept / reject, Disable, recent runs
- [x] Stream resume + every event type tested in the browser (scripted stream, dropped mid-run); `npm run check` clean
- [x] R45 chat sidebar: agent picker (`listAgents`, active only), agent name in the header, new conversation on
  switch, `agent_key` to `/chat`, "Open run" from the `done` frame's `run_id`; `authFetch` for chat and run streams
- [x] R46 agent form (`components/custom/agents/AgentFormDialog.tsx`, `AgentEditor.tsx`): New agent / Edit on
  `/agents`, `PUT /agents` (key, name, description, harness, skills, teams, profile), edit prefilled from
  `GET /agents/{key}`, zod check + server errors (403) in the form, "Improve with AI" via `POST /agents/enhance-prompt`
- [ ] Click-through in the browser as a signed-in admin, and a real run (needs a workspace OpenAI key)

## Later
- artifacts UI.
