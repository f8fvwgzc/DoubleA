# AI-DLC state

**Phase:** Construction  **Unit:** U5 oce-svc (built, E2E open)  **Plan:** [construction/plans/r88-openclaw-enterprise.md](construction/plans/r88-openclaw-enterprise.md) (R88: OpenClaw → OpenClaw Enterprise)

| Phase | Stage | State |
|---|---|---|
| Inception | Requirements | ✅ [inception/requirements.md](inception/requirements.md) (keep adding) |
| Inception | Specs / app design | ✅ [../spec.md](../spec.md), [../specs/](../specs/) |
| Inception | Units | ✅ U1 infra · U2 work-svc+auth · U3 frontend+tables · U4 context-svc · U5 oce-svc |
| Construction | U1 infra | ✅ Docker Compose (k8s parked) |
| Construction | U2 work-svc + auth | ✅ middleware, Cedar PARC (R22), agents as users (R23/R24), 40 policy tests |
| Construction | U3 frontend + tables | ✅ all pages, role picker, console, optimistic + realtime, tested in browser. R60–R66 (sign-in/up tabs, Microsoft sign-in wired, theme + EN/JA, Inter + Noto JP, zod, zustand, toasts/dialogs, refresh-token session, WS-first realtime, prod build) and R80–R81 (shadcn shell from the user screenshots, workspace menu, Teams tree, Create team / Create project) done; 50-finding review fixed. R85 built: path routes, project tabs (Overview, Work board with open count, Calendar `/:month?`, Reports, Retrospective), Kanban with drag and drop + status List (Backlog, Ready, In Progress, Wait, Hold, Done, Canceled; new issues only in Backlog), Linear-style filters and saved views at `/work/view/:viewId`; interim board on the flat issue cache + `sort_order` PATCH until R52; 23-finding review fixed (team and My issues tabs as paths too; plan `r85-project-tabs-board.md`); browser check on :5173 open. Open: R76 frontend (waits for the work-svc project-repo routes), lazy agentic chunks (needs chat/run openers split out) |
| Construction | U4 context-svc | ✅ ontology 46 nodes / 228 edges, async sync (idempotent per event id), repo code graph + analysis, search with vector leg (Neo4j vector indexes), agent context, Organization settings; e2e tested. R76 repos per project ([plan](construction/plans/u4-github-repos.md)): context-svc done; work-svc + frontend open |
| Construction | U5 oce-svc (+ artifacts) | ✅ built (superseded by R88: OpenClaw, its console and the key sync to it were removed in R88 step 1; runner `oce`, models.sync bumps the Redis settings generation): OpenClaw 2026.12.13 adapter, Codex sandbox per run, scheduler, resumable run SSE + stop/pause/resume/messages/approvals, tool bridge (run token, Cedar per call), orchestrator proposals, model router (R59), ingress `:8080` + admin-only OpenClaw console (R41, R42: trusted-proxy, password or Entra), agent rules per workspace with a home workspace per agent (R46 review, 3 rounds; invites refuse agents), OpenAI key sync to OpenClaw on save/remove + chat effort per run (`models.sync`, effort providers, 2 review rounds), clear OpenAI billing errors; 89 + 257 tests. ⏳ E2E (needs OpenAI key + GitHub App) — [plan](construction/plans/u5-oce-svc.md) |
| Construction | U7 work-svc data layer (R47–R52) | ⏳ designed: 4 specs + [plan](construction/plans/u7-work-svc-data.md) (9 slices, 6 Alembic revisions on `8e4d2b6a1c90`); handed to the work-svc handler session |
| Docs | docs site (R67) | ✅ `docs-site/`, `make docs` → :4000; 50 pages EN + JA, API reference from OpenAPI + RPC, `docs:check` — [spec](../specs/docs-site.md) |
| Operations | deploy (k8s, F5 ingress) | ⏳ parked |

## Next step
U5 E2E (blocked on OpenAI credits since R88 step 3 landed: OCE refuses to start an Agent while the account has none; all data but logins was reset on 2026-12-17, so set up key, models and agents first): with NON_AGENTIC=FALSE, a workspace OpenAI key (Organization settings) and a GitHub App: a person
creates agents (R89: none is built in) → one proposes tasks → a code agent's run on a test repo opens a PR. Frontend for runs
(live view drawer, stop/pause/resume/message/approve, Run task, proposals, disable, R45 chat with any agent, R46
agent create/edit form with "Improve with AI") is built; R82 (Agent page = chat with pins, composer, voice; agent
setup and skills on /organization) is built; its backend is done too (saved private chats, models, skills, voice, chat approvals; migration `c845e4efef6e`), the frontend still has to move off in-memory chats: [plan](construction/plans/r82-agent-chat.md); the signed-in
click-through and a real run are open (no OpenAI key here). Context pack uses
`context.issue` only (`context.propose`, `code.*` as tools: later). Still open from U4: a real GitHub App run, a real
embeddings run.
- U6 RAG + context-impact + plan reviews (R68–R75): step 1 (RAG: task vectors, HNSW, Redis cache, rerank) and 1b (uploads → Documents, content-hash dedup, R77/R78; Files panel on the issue page) done; next step 2 similar issues/tasks — [plan](construction/plans/u6-rag-impact.md).
- U7 work-svc data layer (R47–R52): outbox + gapless sequencer, board/list read path, Linear-depth API,
  notifications observers — [plan](construction/plans/u7-work-svc-data.md). Starts with slice 1 (migrations); history
  retention 400 days confirmed by the user.
- R79 public ids (2026-12-17): done in work-svc (migration `8e4d2b6a1c90`: task number/identifier ENG-12.3,
  project slug_id), context-svc graph, the frontend (`lib/links.ts`; old `/project/<uuid>` links redirect) and
  oce-svc runs (migration `879cf3a38b36`: `runs.number` per workspace from `run_counters`; drawer `?run=12`, old
  `?run=<uuid>` links swap to the number).
- R87 Codex threads (2026-12-17): backend done — real sandbox (bubblewrap + seccomp), task threads resumed across runs, assigning to a code agent starts work, `web_search` tool: [plan](construction/plans/r87-codex-threads.md). Open: a real code run (needs OpenAI credits), the frontend thread panel.
- R83/R84 team settings + iterations (2026-12-17): done. Cycles are renamed Iterations everywhere (migrations
  `5b7e9c2d4a61` rename + cadence, `9d3f6a1b2c47` team time zone; graph node `Iteration`). work-svc: iterations API,
  cadence planner (`utils/iteration_plan.py`), close/rollover, 10-min sweep, team labels API. Frontend: sidebar gear
  (owner/admin), Team settings dialog (Basic information, Members, Labels, Iterations), `/team/:key/iterations`,
  issue Iteration picker. Members: owners first, add/role/remove; the server keeps the last owner (409) and removal
  drops the team's project memberships. Spec: [../specs/iterations.md](../specs/iterations.md).
- R86 agents do a member's work through chat (2026-12-17): built in work-svc + oce-svc (agent AND person Cedar rule,
  10 tools, writes ask first); tests green, live RPC checks done. Open: a real chat turn (OpenAI account has no
  credits) and the docs-site RPC pages — [plan](construction/plans/r86-agent-platform-actions.md).
- R88 OpenClaw Enterprise (2026-12-17): step 1 removed OpenClaw (runner `oce`); step 2 runs OCE locally on k3d (`make oce-up`, `make oce-check` passes: Console, admin sign-in, API key). Step 3 (oce-svc → OCE) is built and synced live (Namespace, key, one Agent per model and effort); a chat turn is not verified yet because the OpenAI account has no credits, and the adversarial review is open — [plan](construction/plans/r88-openclaw-enterprise.md), [per environment](../specs/deploy.md#openclaw-enterprise-by-environment-r88).
- R89 + R90 (2026-12-17): no built-in agents; every agent a person creates is its own OCE Agent (named by its key in `dw-<workspace>`, created at save, started at the first run, removed on disable). Built, migration `a90c1e5d7b24` applied, checked live except a successful chat (no OpenAI credits). Plan: [construction/plans/r90-agents-in-oce.md](construction/plans/r90-agents-in-oce.md). A second review found 30 defects ([construction/plans/r90-review-findings.md](construction/plans/r90-review-findings.md)); all are fixed and re-checked live. Open: the frontend sends `create: true` on "+ New agent"; a real chat turn (OpenAI credits).
- R91 (2026-12-20): control API `/v1` of oce-svc for any project: configure OpenAI, agents, skills, Codex plugins, sandboxes, services, authz-svc per namespace; ask agents (OCE) or assign dependent tasks (Codex, own scheduler); installer for Kubernetes with OCE's published images. Spec: [../specs/oce-control-api.md](../specs/oce-control-api.md), API document: [OCE-API.md](../services/oce-svc/docs/OCE-API.md), plan: [construction/plans/r91-oce-control-api.md](construction/plans/r91-oce-control-api.md). Checked on a new k3d cluster with a fake OpenAI endpoint; open: a run with a real OpenAI key.
- R92 (2026-12-22): agents of oce-svc reach people first: channels (Slack, Google Chat, signed webhook), schedules, the tool `notify`, events to channels; `make oce-one` installs all of it on one computer and `make oce-try` tries it through the API. Spec: [../specs/oce-control-api.md](../specs/oce-control-api.md), plan: [construction/plans/r92-proactive-agents.md](construction/plans/r92-proactive-agents.md). Open: a run with a real OpenAI key, the real Slack and Google Chat, a Linux computer; answers from Slack are not built.
