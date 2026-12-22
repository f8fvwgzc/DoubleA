# Requirements (from the user)

Newest first inside each group. Date = when the user asked.

## Code rules (2026-12-16)
- R1. Frontend files: **max 200 lines** each, proper folder structure. (oxlint `max-lines`)
- R2. Python files: **max 500 lines** each. (`scripts/check_lines.py`)
- R3. Python uses **lazy imports** (PEP 810 `lazy import` / `lazy from`, Python 3.15).
- R4. Features import each other module-to-module; shared helpers live in a `utils/` package.
- R5. Formatting/linting: Python **Black** (+ Ruff lint). TSX **Prettier** (+ oxlint; typescript-eslint does not support TS 7 yet).
- R6. Docs are small linked `.md` files: AGENTS.md, index.md, spec.md, specs/, aidlc-docs/ (AI-DLC).

## Run (2026-12-16)
- R7. No Kubernetes for dev. Run every project locally. Infra (Postgres+pgvector, Neo4j, Redis, MinIO) in Docker containers.
- R8. Rename `web/` → `frontend/`.

## Deploy — later (2026-12-16)
- R19. Each service owns its k8s yaml in its own `manifests/` folder.
- R20. ConfigMaps, nginx / F5 ingress live in `k8s/local/` and `k8s/azure/`.
- R21. Infra in `infra/local/` and `infra/azure/`; Azure with Terraform (VNet, AKS, Postgres, WAF + exclusions). Not now: build when we reach deploy. See specs/deploy.md.

## Auth (2026-12-16)
- R9. No `auth/` package: a `middleware/` package validates the token on **every** request.
- R10. Authorization with **Cedar** policies (cedarpy, the Rust engine). Users and agents are principals.
- R11. Roles:
  | Role | Rule |
  |---|---|
  | `platform_admin` | Creates workspaces (platform console). |
  | `workspace_admin` | Full access to that workspace. |
  | `team_owner` | Any member can create a team; the creator is its owner. Invites workspace members into the team, assigns project leads. |
  | `project_lead` | Assigned by the team owner; manages that project. |
  | `member` | Invited into a workspace. |
  | `guest` | Read + comment only. |
- R12. One user can hold several login roles (e.g. platform_admin + workspace_admin) → login asks which one. Need a dev user with exactly that pair.
- R13. **Artifacts**: outputs of OpenClaw / Codex app-server on issues and tasks. Never public; visible only at team or project level.
  (superseded by R88: OpenClaw Enterprise takes OpenClaw's place.)

## Data (2026-12-16)
- R14. Linear-like tables. User proposed 21 in an earlier chat (not on this machine); rebuilt as 21 + `project_members` + `artifacts` = 23. See specs/data-model.md.

## Frontend (2026-12-16)
- R15. shadcn (Solid port) in `components/ui` stays untouched; app UI wraps it in `components/custom`; UI is configurable.
- R16. TanStack Query caching, optimistic updates, Linear-style local-first: IndexedDB persistence.
- R17. Browser tab title shows page title + breadcrumbs (+ unread count).
- R18. Notifications over SSE and WebSocket; REST is OpenAPI.

## Cedar core and agents (2026-12-16)
- R22. **Cedar decides everything.** Every allow/deny lives in `.cedar` files checked against `schema.cedarschema`,
  PARC style: Principal (`User` in `Role` entities), Action (grouped), Resource (hierarchy), Context
  (active workspace, agentic flag). Python only maps rows to Cedar entities and calls the engine. No role checks in Python.
- R23. **Agents are users.** Agents created through OpenClaw are stored in the same `users` table (`kind = agent`)
  and join workspaces, teams and projects as members, like people. Flow: frontend → F5 ingress → work-svc → oce-svc;
  work-svc saves the agent only after oce-svc created it. (superseded by R88: OpenClaw is removed; agents are created
  through oce-svc.)
- R24. **Agent rules come from Cedar.** An agent's tool and work permissions (`tool.*`, `issue.*`, …) are Cedar
  decisions. Agents ask work-svc for them (`authz.rules`); work-svc also sends them with every oce-svc call.
  oce-svc no longer owns tool allow/deny lists.

- R25. **Typed ontology for the context graph** (like omnigraph's `.pg`). context-svc declares node and
  edge types with typed properties, keys, enums, `@card`, `@unique`, `@index`, and refuses writes that break them.
  At least **150 edge types**; every core type (Workspace, Team, Project, Issue, Task, Artifact, User, Comment,
  Activity) has at least **15** edge types. Activity is modelled as edges too (`CREATED`, `ASSIGNED`, …, with time).
  The context graph is **declared as code** (`context-graph.yaml`: graphs, schema files, mapping, indexes, stored
  queries, sources), with plan/apply like omnigraph's `cluster plan/apply`.
- R26. **Neo4j indexed at a high level**: uniqueness constraints, range, text, full-text, vector and relationship
  indexes, generated from the ontology + config and applied idempotently.
- R27. **work-svc → context-svc over JSON-RPC, async, after the Postgres commit.** Every create/update/delete is sent
  once it is committed. A missed batch is caught up by `sync_id`; a full backfill pages through work-svc.
- R28. **Repository knowledge.** context-svc snapshots repositories through a **GitHub App installation token**
  (and local paths in dev) and stores: tree-sitter AST (files, classes, functions, calls, imports), configuration,
  dependencies and file data (content in MinIO, metadata in Neo4j).
- R29. **Agents get knowledge from context-svc.** OpenClaw agents in codex app-server ask context-svc (Neo4j) for
  work and code context before heavy engineering. Reads are Cedar-checked (agent = principal). (superseded by R88:
  OpenClaw is removed; chat and plan agents go to OpenClaw Enterprise, code agents to Codex app-server.)
- R30. **Search is served by context-svc.** Postgres (work-svc) stays the canonical store. Search, related items and
  context packs come from context-svc; work-svc proxies search and filters results with Cedar.

## Code knowledge and Organization settings, third ask (2026-12-16)
- R56. **Graphify-style code analysis** (ideas from Graphify-Labs/graphify, ported, not adopted): NetworkX over the
  code graph — Louvain communities, core abstractions (degree), bridges (betweenness), PageRank, import cycles,
  surprising links, questions worth asking, possibly-unused code; call/import edges carry confidence
  (EXTRACTED / INFERRED / AMBIGUOUS). Results go back into Neo4j for agents and the UI.
- R57. **Agents propose issues from code knowledge**: from a chat message or an issue, propose title, description,
  priority, labels, people, similar issues, the files likely to change and the blast radius (`context.propose`,
  `code.affected`).
- R58. **Organization settings, workspace admins only** (sidebar "Organization", Cedar `settings.manage`): the
  GitHub App, the workspace OpenAI key (agentic, hidden by NON_AGENTIC; the user confirmed it stays in our UI, not only
  the OpenClaw console) and repositories (connect, sync, remove,
  graph report). Secrets are encrypted at rest; the API returns hints only. Replaces the location in R44.
  (superseded by R88: the OpenClaw console is removed.)
- R59. **OpenAI connection and model choice** (Organization settings, admins, agentic): base URL (default
  `https://api.openai.com/v1`) + API key; saving checks the key by listing models. The page shows models released
  in the last 3 months; the admin enables models, picks the reasoning efforts each may use and a default model.
  **Only enabled models are used**: oce-svc routes every agent chat and every Codex app-server task to an enabled
  model and effort (model router), and OpenClaw is configured with that list only. (superseded by R88: OpenClaw and
  its model-router files are removed; the router still routes only to enabled models, and step 3 sends the list to
  OpenClaw Enterprise.)

## Agentic runtime — oce-svc (2026-12-16)
- R31. **OpenClaw runs locally** (Docker Compose, next to the infra) and oce-svc drives task execution through the
  **Codex app-server** (JSON-RPC). Config lives in the repo, secrets in `.env`. (superseded by R88: OpenClaw is
  removed from Docker Compose; OpenClaw Enterprise runs on a local k3d cluster from R88 step 2. Codex stands.)
- R32. **Orchestrator agent.** Each workspace starts with one system agent, `orchestrator`. It is the only agent at
  first. It designs new agents (prompt, skills, harness, teams) as proposals; a human accepts: a workspace admin
  (`agent.manage`), or since R46 an owner of every team the proposal names (`agent.create`). A key that already
  exists is refused (409), never replaced; then the normal create flow runs (UI → F5 → work-svc REST → oce-svc JSON-RPC → `users` row). Agents never create
  agents on their own (agent.cedar forbids `manage`).
- R33. **Agents reach work-svc only through tools that oce-svc bridges to work-svc JSON-RPC**, with a short-lived
  agent run token minted by work-svc. Every tool call is a Cedar check with the agent as principal (R22, R24).
  Agents are members in work-svc like people (R23).
- R34. **GitHub App per workspace.** A workspace admin sets it in the UI (frontend → F5 → work-svc). work-svc keeps
  the private key encrypted and never returns it; it mints short-lived, repo-scoped installation tokens for
  context-svc (read) and oce-svc (Codex: branch + PR, never the default branch).
- R35. **Every agent call is a run.** Any of the N agents is called through oce-svc `runs.*`: work-svc checks Cedar,
  sends `rules` + run token, oce-svc assembles the prompt, picks the harness, streams events, and writes results
  back through work-svc.
- R36. **Prompt enhancement and harness config** live in oce-svc: layered, versioned prompts (base → agent profile →
  skills → harness → Cedar rules → context pack → input); an enhancer turns a rough agent description into a
  structured profile that a human reviews. Harness profiles hold model, sandbox, approval, limits.
- R37. **oce-svc documents its own API and config** in `services/oce-svc/docs/` (JSON-RPC methods, REST/SSE, events,
  harness, prompts, OpenClaw, Codex, data). (superseded by R88: `openclaw.md` is replaced by `oce.md`.)
- R38. **oce-svc data:** same Postgres server as work-svc, its own `oce` schema and DB role, own Alembic migrations,
  no cross-schema joins or FKs. No pgvector in oce-svc (knowledge = context-svc, R29). Redis for live run streams.
- R39. **NON_AGENTIC is the one switch** (`.env` locally, ConfigMap `doublea-flags` later). `TRUE`: work-svc never
  calls oce-svc and runs as a plain Linear-like app; oce-svc refuses everything. `FALSE`: work-svc reaches oce-svc.

## Agentic runtime, second ask (2026-12-16)
- R40. **Self-hosted OpenClaw** from the official image, pinned to the latest **stable release tag** (never `latest`).
  oce-svc wraps it; only oce-svc talks to the gateway. (superseded by R88: the OpenClaw image and its tag pin are
  removed; OCE images are pinned by digest.)
- R41. **Same domains locally and in the cloud.** Locally a small ingress (nginx in Docker Compose, standing in for F5)
  on one port serves `doublea.localhost` (app + `/api`) and `openclaw.doublea.localhost` (OpenClaw console). In the
  cloud the same host names under the real domain go through F5. (superseded by R88: the
  `openclaw.doublea.localhost` console host is removed; the app host stays.)
- R42. **OpenClaw console login = workspace admins only**, with Entra ID (OIDC) or username/password. work-svc does
  the login from its `users` table; the gateway token never reaches the browser. (superseded by R88: the OpenClaw
  console, its trusted-proxy gate and the gateway token are removed; Entra and password sign-in to the app stay.)
- R43. OpenClaw gets the OpenAI API key (and other model settings) from `.env` locally, a Secret on k8s.
  Since R58: a workspace admin's key from Organization settings wins (oce-svc reads `secrets.openai_key`); env is the fallback.
  (superseded by R88: OpenClaw is removed; oce-svc still reads the key this way.)
- R44. The GitHub App is configured **from the frontend** (now: Organization settings, R58), see R34.
- R45. **Chat with any created agent** from the UI chat sidebar (frontend → work-svc → oce-svc).
- R46. **Team owners can create agents** for teams they own; workspace admins for any team. Cedar decides.

## work-svc data layer (2026-12-16)
- R47. **Linear-level API** for workspace → N teams → N projects → N issues (fixed statuses) → N tasks (N×M):
  CRUD, filters, sorting, bulk edits, labels, relations, iterations, milestones, comments, at medium Linear depth.
- R48. **No N+1.** Set-based SQL joins, per-request batched loaders (DataLoader), Redis caching with exact
  invalidation; linear-time algorithms (hash maps, `deque`, heaps) instead of nested loops.
- R49. **Built for AKS scale.** Postgres indexes designed per query (composite, partial, covering, BRIN for logs),
  keyset pagination, checked query plans, Alembic migrations, denormalized counters and metadata where they pay.
- R50. **Transactional outbox.** Every write stores its events in the same transaction; a relay publishes them
  (notifications, realtime, context-svc sync). Nothing is lost if Redis or a consumer is down.
- R51. **Notifications** with the observer pattern: subscribers per event type decide who is notified.
- R52. **Kanban board and list view load fast:** one first request returns the columns by status, counts and all the
  metadata they need (people, labels, projects, iterations, milestones); updates come as deltas after that.
  - Design notes (2026-12-17, U7): with NON_AGENTIC=TRUE, issues assigned to an agent show as unassigned and
    agent users and agent data are stripped from every list, card, frame and notification (D10). Event history
    (`activity_log`) is kept `activity_retention_days` = 400 days, then dropped (**confirmed by the user
    2026-12-17**; archiving first is deferred). Specs: [work-svc-data.md](../../specs/work-svc-data.md).

## Agent runtime: sandbox, scheduler, live runs (2026-12-16, third ask)
- R53. **OpenClaw is the runtime, oce-svc the adapter.** Use what the self-hosted OpenClaw image ships: its native
  `codex` plugin (Codex app-server turns), its sandboxing and its built-in scheduler (cron / automations). oce-svc
  wraps them for DoubleA (Cedar rules, prompts, run records, events) and adds what they lack. (superseded by R88:
  the OpenClaw image and its native features are not used; chat and plan go to OpenClaw Enterprise, Codex runs in our
  own sandbox.)
- R54. **Code sandbox for any work**: code runs execute in a sandbox with a toolchain for any language, service or
  web app (Python, Node, Go, Rust, Java, C/C++, build tools). oce-svc owns the on-demand run queue (per-workspace /
  per-agent limits, timeouts); scheduled runs use OpenClaw's scheduler. (superseded by R88: OpenClaw's scheduler
  went with OpenClaw; scheduled runs are not decided yet.)
- R55. **Live run control**: users watch a run live (every message, command, file change), and can stop, pause,
  resume and send a message into the running thread. Transport must be reliable and resumable after a disconnect.
- R60. **Sign In / Sign Up screen** (user, 2026-12-16). Two tabs. Sign In: email + password + "Sign In"
  button, then a separator and a white Microsoft button (Microsoft logo) the same size as Sign In.
  Sign Up: email only + "Sign Up" button. Backend (work-svc, auth): an email-only sign-up endpoint and
  Microsoft Entra ID sign-in (the `entra` provider); frontend: the screen. Split: work-svc handler / frontend handler.
- R61. **Login screen chrome** (user, 2026-12-16): "DoubleA" brand top-left; theme (light/dark) and language
  (EN/JA) toggles with icons, in one row, top-right; an energizing greeting subtitle instead of the dev hint.
- R62. **English + Japanese UI** with a persisted language toggle and one font setup that reads well in both.
  Every route sets the browser tab title to its feature name.
- R63. **Client state + validation**: global UI state in zustand (prefs, auth token, toasts, dialogs); shadcn-style
  toasts and confirm dialogs are driven by that store. Forms validate with zod schemas generated from OpenAPI.
- R64. **Session security, Safari-safe**: short-lived access token, refresh token in an HttpOnly first-party cookie;
  the client refreshes once on 401 (single flight) and keeps tabs in sync. Backend part: work-svc handler.
- R65. **Realtime over WebSocket** (work-svc `/api/v1/ws`) by default with SSE fallback, heartbeat, jittered
  reconnect, token refresh on auth close; production nginx proxies WebSocket and SSE.
- R66. **Production frontend**: vendor chunks, lazy routes with skeleton Suspense and error boundaries, reload on
  stale chunks after a deploy, persisted-cache buster per API shape (version.json per build), nginx
  compression/caching/security headers, no theme flash.

## Documentation site (2026-12-16)
- R67. **Docs site** (`docs-site/`, separate React project, Fumadocs + Next.js static export, pnpm, port 4000,
  `make docs`). shadcn look, left nav + right "on this page" TOC, search, dark/light, code copy + highlighting,
  MDX with KaTeX math and themed Mermaid diagrams. API reference generated from work-svc's live OpenAPI (`docs:sync`);
  JSON-RPC methods of all three services with example payloads; realtime frames. Sections: architecture, API,
  auth + Cedar, data, configuration, agents, knowledge, reliability, the math. Every page links the files it
  describes and labels features Built / In progress / Planned; targets (99.9 %) are targets, not facts.
  `docs:check` fails when the OpenAPI copy or the RPC method lists drift from the code. Spec: specs/docs-site.md.
  User additions (2026-12-17): GitBook-like layout (top tabs + sidebar), polish on the level of anime.js / three.js /
  d3.js docs, a chosen type pair (IBM Plex Sans + Plex Sans JP + Plex Mono), **every page in English and Japanese**,
  light separators, smooth motion (motion/react, CSS; reduced motion respected), colorful but readable typography
  (one hue per section), shadcn/ui elements and affectUI components, readable from mobile to desktop.

## RAG, similar work, context-impact and plan reviews (2026-12-16)
- R68. **RAG on 1536-d OpenAI embeddings** (`text-embedding-3-small`; model and dimensions are config, a change re-embeds).
  Steps: chunk → embed (incremental by text hash) → **HNSW index only** (no exact scans over all vectors) → hybrid
  retrieval (vector kNN + full-text + graph) → fusion → **rerank** → context pack. No slow algorithms: every step is
  bounded by k candidates, never by the size of the workspace.
- R69. **Redis caches embeddings**: text and query vectors by (model, dimensions, sha256 of the text), and the
  similar-work lists. Same text → no second API call, across services and restarts.
- R70. **Similar issues** in the issue page's Properties panel and **similar tasks** in the task dialog. Computed when
  an issue or task is created or its title/description really changes (not for a typo), stored, and only read when a
  page opens — not a search per view.
- R71. **Context-impact engine** in Python (ideas from f8fvwgzc/assessment-engine, ported, not the Rust crate):
  every change to an issue or task is scored — field magnitudes, text diff with typo tolerance, semantic version
  bump, affected tasks with an action each, plan conflicts, re-plan score and a recommendation. Accidental or
  cosmetic edits (typo fixes, stray words) are recognised as such and do not trigger reviews.
- R72. **Review plan** (agentic): while an issue is InProgress and its tasks run (e.g. in the Codex app-server), a
  change with enough impact shows a "Review plan" button. An oce-svc agent turns the assessment into a proposal (next
  steps). Accept applies it through work-svc (Cedar); reject keeps the in-progress tasks running unchanged.
- R73. **Extended Plan** (agentic): when every task of an issue (people's and agents') is Done, an agent reviews the
  whole issue — description vs. what was delivered, comments, code changes — and proposes an Extended Plan
  (follow-ups, gaps, tests, docs) for a person to accept or dismiss.
- R74. **Agent memory**: agents get knowledge from context-svc (context packs + assessments) and keep a memory per
  workspace, team, project and issue (`memory.md`-style digests plus Decision/Learning nodes), refreshed when an
  assessment says the scope really changed. Proposals cite the data they are based on.
- R75. **NON_AGENTIC=TRUE** turns all of R71–R74 off and hides their buttons and panels; similar issues and tasks
  then come from full-text similarity only (no embeddings, nothing sent to an AI provider).

## GitHub repositories per project (2026-12-17)
- R76. **Connect GitHub repositories from a project's settings.** Organization settings (workspace admins): GitHub
  App ID, Installation ID and private key (PEM), all required. Saving checks the PEM, then checks the connection with
  GitHub (app JWT → installation) and shows the result; a failed or offline check does not refuse the save (the user
  cannot reach the App from every machine). A **project settings dialog** lists the repositories the installation can
  access (work-svc mints the token; the key and tokens never reach the browser) and connects one to that project.
  **A repository may serve several projects** (one row per workspace, linked to projects). **Workspace admins, owners
  of the project's team and the project's lead** may list and connect (Cedar `repository.connect` on the Project).
  Connecting starts indexing in context-svc, which links the repository to its projects. Testable with a fake GitHub.
  Moves "connect a GitHub repository" out of Organization settings (R58), which keep the GitHub App, the repository
  list (sync, remove, graph report) and local folders (dev).

## Uploads in the knowledge graph (2026-12-17)
- R77. **Uploaded files reach context-svc**: every upload (issue or task; a folder = its files with their relative
  paths) writes a sync event; context-svc extracts the text (text, Markdown, code, JSON/YAML/CSV, HTML, PDF,
  Word/PowerPoint/Excel), chunks it, full-text indexes it and embeds it (R68) so search, similar work and agents see
  it. Vectors stay in Neo4j with the graph (not pgvector); Postgres keeps the attachment row, MinIO the bytes.
- R78. **Same content is one thing**: uploads are identified by the sha256 of their bytes. Re-uploading the same
  file (same name, same content) to the same issue/task adds nothing — only the date would differ. Same content
  under another name or place is stored once in MinIO, extracted once and embedded once, and appears **once** in
  search and related-work lists (with the names it has). Only a real content change is extracted and embedded again.

## Public IDs (2026-12-17)
- R79. **No raw UUIDs in the UI** (like Linear): ids stay UUIDv7 inside (keys, API, events, graph), but URLs and
  screens show only public ids. Team `ENG` (`/team/ENG`), issue `ENG-12` (`/issue/ENG-12`), task `ENG-12.3`
  (per-issue number; `/issue/ENG-12?task=ENG-12.3`), project `<name-slug>-<12 hex>` (`/project/launch-1a2b3c4d5e6f`;
  renaming keeps links working), workspace `slug`. Old `/project/<uuid>` links redirect. Agent runs (oce-svc) get a
  number too, so the run drawer does not show `?run=<uuid>`.
- R80. **App shell follows the user's reference UI** (user, 2026-12-17, 3 screenshots: Linear-like, shadcn): shadcn-style
  collapsible sidebar (Cmd/Ctrl+B; drawer on mobile) with a workspace-name menu (workspace switch, organization
  settings, members, my account, Language EN/JA, Appearance light/dark/system), search + new-issue buttons, Inbox /
  My issues / Agents / Projects, a Teams tree with each team's projects; header with sidebar trigger + breadcrumb and
  the user menu on the right. Theme and language toggles move from the header into the workspace menu (the sign-in
  page keeps its toggles). Settings pages get a left sub-nav and card sections.

- R81. **Sidebar items and create flows** (user, 2026-12-17, refines R80): main list Inbox, My issues, Agent
  (agentic), a gap, then Project overview, Requests, Knowledge & Artifacts, Compass. A "Teams" label (light gray,
  smaller) with a + that opens a Create team dialog: any workspace member may create a team and becomes its
  team_owner (POST /workspaces/{ws}/teams). Each team row: name, chevron to fold/unfold, and a + that opens a
  Create project dialog (POST /teams/{team}/projects). Who may create projects (user, 2026-12-17): all workspace
  members, in any team of their workspace; guests and agents never (Cedar `member-project-create`). Both sides use the
  OpenAPI contract (work-svc schema → Hey API SDK); API questions go through the work-svc handler.

- R82. **Agent is a chat page; agent setup moves to /organization** (user, 2026-12-17, screenshot of a chat home
  "What would you like to work on?"). `/agents` (sidebar "Agent") is only chat: a resizable chat list on the left
  with a Pinned group (drag and drop to order) and the other chats; each row shows the chat name and, below it in
  smaller light-gray text, the issue or task and the project it is about. The main area is the chat, or when empty a
  heading and a full-width composer: + (attach files), "Ask before actions" / "Approve on my behalf" (within Cedar,
  never past it), the workspace's configured models with their reasoning effort (R59), a mic (voice note,
  transcribed with OpenAI `gpt-transcribe` through the workspace key) and a live-voice button. Under the composer: a
  scope breadcrumb (workspace › team › project › iteration) and a Skills dropdown to pick skills from the registry;
  no browser control for now. Live voice: OpenAI `gpt-realtime-2` (built on `gpt-realtime-2.1`: `-2` is deprecated) talks with the user and hands every lookup or
  action to the chosen DoubleA agent, so Cedar, approvals and run history still apply (user's choice). The chat side
  panel stays and shows the same chats. Creating and editing agents, agent proposals, the skill registry and the
  OpenAI key all live on `/organization`. NON_AGENTIC=TRUE hides all of it.

## Team settings, labels and iterations (2026-12-17)
- R83. **Team settings dialog** (user, 2026-12-17, screenshots): hovering a team in the sidebar shows a gear, only to
  the team's owner and workspace admins (Cedar `team.update`). It opens a Team settings dialog with a left menu:
  Basic information (name, description, color; the key is fixed), Labels and Iterations. Labels: the team's own
  labels (create, rename, recolor, delete; a deleted label leaves its issues) next to the workspace labels (read-only
  there). Issues carry labels; a team label only applies to that team's issues.
  Members (user, 2026-12-17): the dialog's Members section lists the team's people and agents with their role;
  owners and workspace admins add workspace members, switch a role between Owner and Member, and remove people.
  A team always keeps at least one owner (409); removing someone also drops them from the team's projects.
- R84. **Iterations, not cycles** (user: "No cycles! Iterations!"): the planning period is called an Iteration
  everywhere (table `iterations`, `issues.iteration_id`, API, graph, UI). An iteration belongs to one team and is
  numbered per team ("Iteration 21", never reused), with dates, an optional name and goal. Issues of that team join
  at most one iteration; a project's issues show which iterations they are in (projects own none). Team cadence
  ("Cadence and rollover"): automatically create iterations on/off, length 1-8 weeks, a schedule anchor (first
  start), how many planned iterations to keep ahead, and what happens to unfinished issues at the end: move to the
  next iteration, back to no iteration, or "review and choose a destination" (the iteration waits under
  "Awaiting closure" until someone closes it). Saving shows "Periods after change" first; started and past
  iterations never move, planned ones are re-dated. `/team/ENG/iterations` lists Current and planned / Past periods
  (and Awaiting closure), with Create period (dates + optional goal), Edit and Review to close for owners/admins.
  A team's days start at midnight in its time zone (set with the cadence; the browser's by default). Periods
  made by hand never move with the cadence.
- R85. **Path routes, project tabs and a Linear-style work board** (user, 2026-12-17): navigable state lives in the
  path, not in query params (`/search?q=` keeps its query: that is the search text). The agent page is `/agent` and a
  conversation `/agent/:convoId`; old `/agents…` links redirect. A project page has tabs, each its own route:
  Overview `/project/:id`, Work board `/project/:id/work` (the tab shows the count of open issues), Calendar
  `/project/:id/calendar/:month?` (YYYY-MM), Reports `/project/:id/reports`, Retrospective `/project/:id/retrospective`.
  The work board has a Kanban layout (drag and drop between and within columns, like Linear) and a List layout;
  both show exactly the statuses Backlog, Ready, In Progress, Wait, Hold, Done, Canceled. Filters like Linear
  (status, priority, assignee, labels, milestone, iteration, text), and saved views like Linear ("Add view": name,
  layout, filters; personal or shared) stored with `project_id` in work-svc views, each at
  `/project/:id/work/view/:viewId`. New status **Hold** (after Waiting, before Done; open but not active work; the
  UI calls Waiting "Wait"). **Issues always start in Backlog**: creating an issue takes no status (work-svc ignores
  one), the new-issue dialog has no status field, and only the Backlog column offers "+". Calendar: the month's
  issues by due date, plus milestone and project target dates. Reports: issues by status, priority and assignee,
  and created vs completed over time. Retrospective: completed, canceled, slipped (past due and still open), and
  time from created to done.
- R86. **Agents do a member's work through chat** (user, 2026-12-17: "are they can create new team? create project
  create issues and what user can do? all things do through the chat? that is also require!"): in a chat (or plan /
  code run) an agent can create teams, projects, issues and tasks, update an issue (title, description, status,
  priority, estimate, assignee, labels, iteration, milestone, due date, and move it to another project of the same
  team), update tasks and comment, and look up what it needs for that (teams with their members, labels and open
  iterations; projects; an issue's tasks). **Rule: an agent action is allowed only when Cedar allows it for the agent
  AND for the person who started the run**, checked in work-svc on every call, so nobody gets more through an agent
  than they have themselves. Agents still never administer (workspace settings, members, team settings, labels,
  views, project leads, milestones, agents) and never delete; to drop an issue they set it to Canceled. A team an
  agent creates is owned by that person, and the agent joins it as a member. Agents create projects only in teams
  they are members of. With a chat's "Ask before actions" every one of these writes asks the person first.
  `NON_AGENTIC=TRUE` hides all of it.
- R87. **Codex is a member you hand work to, and you talk with its thread** (user, 2026-12-17: "that codex is again
  one of member! then assigne to Codex issue and issue inner tasks! … codex app-server is runs in the sandbox and how
  to directly that thread/session with discuss that user right! this is high priority with the task execution!"):
  code agents (harness runner `codex`, like the built-in `coder`) are members like every agent (R23). Assigning an
  issue or one of its tasks to one starts a code run straight on Codex app-server in the sandbox, never through
  OpenClaw; the person who assigned it is the run's starter, so R86's rule applies (agent AND person). Each task (or
  an issue without tasks) keeps **one Codex thread**: its repo folder, branch and Codex session survive between runs.
  The person talks with that thread directly: while a turn runs a message steers it; after it ends a message resumes
  the same thread (`thread/resume`) in a fresh sandbox container, and the result lands on the same branch / PR.
  The sandbox is real: Codex's own sandbox (bubblewrap: writes only in the repo, network per harness) runs inside a
  per-run container with no Linux capabilities and a seccomp profile that adds only user namespaces to Docker's
  default. Agents also get `web_search` (OpenAI's hosted search, run by oce-svc, allowed by Cedar), which works with
  the sandbox network off. Scheduling stays in oce-svc (Redis queue, workers); chat and plan runs go to OpenClaw,
  code runs to Codex. (superseded by R88: chat and plan runs go to OpenClaw Enterprise.)

## OpenClaw Enterprise (2026-12-17)
- R88. **OpenClaw Enterprise replaces OpenClaw** (user, 2026-12-17: "Just Remove current OpenClaw! OpenClaw
  Enterprise is the point. hit that point."): chat and plan runs go to OpenClaw Enterprise (OCE: the OCC control
  plane plus one gateway per Agent), not the open-source gateway image `ghcr.io/openclaw/openclaw`, which is
  removed from compose, the Makefile, the ingress and the sandbox build. oce-svc drives OCC through its HTTP API:
  workspace → Namespace, the workspace's OpenAI key → a Credential Source, enabled models and efforts → Agent
  Configurations, runs → `POST /agents/:id/chat`. Codex code runs stay in our own per-run sandbox (R54, R87); Codex
  is installed from its pinned npm package instead of being copied out of the OpenClaw image. Dev now runs OCE on a
  local k3d cluster (`occ dev up`), which changes "dev runs locally, not on Kubernetes" for the agentic profile only;
  every other service stays in Docker Compose. OCE is pre-1.0 with sha-only images: pin both images by digest from
  one commit (this replaces R40's release-tag pin for OCE). OpenShell sandboxing needs an AMD64 Linux host, so it is
  off on Apple Silicon dev machines and on for Linux clusters. Evaluation: construction/plans/openclaw-enterprise-evaluation.md.
  `NON_AGENTIC=TRUE` hides OCE (console included) like every agentic part.
- R89. **No built-in agents** (user, 2026-12-17: "initial agents also necessary? I don't think so all agents
  remove! then admin can create + New Agent"). A workspace starts with **no agents**: `planner`, `assistant`,
  `coder` and `orchestrator` are no longer seeded or re-created (this replaces R32's "each workspace starts with
  one system agent"). Admins and team owners create every agent with "+ New agent" (R23, R46); each one runs
  through OpenClaw Enterprise (chat, plan) or Codex (code), as R88 says. Harness profiles and skills are still
  seeded. No route may assume an agent key: chat, propose-tasks and run-task take the key the caller gives, or
  pick the workspace's first agent that fits, or answer a clear "create an agent first" (409). R32's proposals
  ("Ask" → the orchestrator designs an agent) stay in the code but have no agent to run them until an admin can
  mark an agent as the designer; that was parked here and is taken up again by R90. The same day the user had all workspace data except logins
  deleted ("previous all datas remove! and username password etc identification leave!"), so the workspace is
  set up again from the frontend: OpenAI key, models, skills, agents.
- R90. **Every DoubleA agent is an OpenClaw Enterprise Agent** (user, 2026-12-17, looking at an empty OCE Console:
  "frontend new agent add after that agents all OCE side and work-svc that handling user table into also member
  like register all agents! agents are all follow the policies of cedar! and harness also work right! ... what I
  configure in frontend that will always oce-svc to configure any agentic things ... skill, agents create remove,
  proposals, chat with agent, work-svc all informations knowledge graph and rag etc"). Creating an agent in the
  frontend registers it in three places at once: work-svc (a `users` row and a workspace member, R23), the oce-svc
  registry (prompt, skills, harness) and **OCE** (an Agent in the workspace's Namespace, named after the agent and
  visible in the OCE Console). Editing updates all three; disabling or removing takes it out of OCE. This replaces
  R88 step 3's "one OCE Agent per enabled model and effort": the frontend is the only place anything agentic is
  configured, and oce-svc carries it to OCE. Cedar still decides every tool call and the harness still sets the
  limits. Proposals (R32) work again without a built-in orchestrator (R89). An agent on OCE reaches work-svc data,
  the knowledge graph and RAG through its tools. Design: construction/plans/r90-agents-in-oce-design.md.
  Decided with the design (2026-12-17; the user asked for the integration, these follow from it and can be changed):
  (1) model and effort belong to the **agent**, because OCE fixes them per Agent; a chat's own choice is only
  reported, so the chat's model picker becomes read-only for OCE agents (this changes R82's per-chat model);
  (2) the OCE Agent is named by the agent **key** (OCE cannot rename an Agent); (3) "+ New agent" fails with a
  clear error while OCE is down or OpenAI is not set up: all three places or none. Agents are created in OCE at
  save and started only when a run needs them: this machine fits two running Agents (2560Mi each), the one unused
  longest is stopped first. "Improve with AI" calls OpenAI directly with the workspace key (it must work with zero
  agents; this changes R88 step 3, where it went through an OCE Agent). An admin ticks "May design new agents" on
  an agent to bring proposals (R32) back. Two new agent tools reach RAG and the knowledge graph.

## oce-svc as a control API for any service (2026-12-20)
- R91. **Any service can configure and use OpenClaw Enterprise through oce-svc** (user, 2026-12-20: "open claw control
  plane doing all things external service API through configure able to oce-svc adapters create into oce-svc",
  "api documents are in one .md file and which api call what type of header, payload require"). oce-svc works without
  work-svc:
  1. **Control API** `/v1` (REST, header `x-api-key`): namespaces (teamA, projectA …), the OpenAI key and models,
     agents, the skill registry, Codex plugins, sandbox profiles, external service adapters, the OCE Console link.
  2. **Configured at deploy**: a bootstrap file (ConfigMap) is applied at every start, so on Kubernetes the first
     setup needs no manual step. It can be changed through the API afterwards.
  3. **Agents ask authz-svc**: an adapter asks a configurable external authorization service before a tool call, a
     Codex command or file change, and before work starts. Other services can ask through the same adapter.
  4. **Two ways to use an agent**: ask it (one run, an answer), or assign it tasks (task groups).
  5. **Task scheduler**: tasks with prerequisites, parallel where possible, retried or sent back "until okay". OCE has
     only native cron automations (no dependencies between jobs), so oce-svc owns the scheduler.
  6. **Limits are configuration**: at most 20 tasks per group by default, with a parallel limit per group and
     namespace.
  7. **OCE runs from its published images**, the latest channel resolved to a digest; DoubleA builds only oce-svc (the
     adapters and the API).
  8. **One document**, `services/oce-svc/docs/OCE-API.md`: every call with headers, payload, answer and errors.
  work-svc keeps its JSON-RPC (`/rpc`); nothing changes for the DoubleA app.

## Agents that reach people first (2026-12-22)
- R92. **Proactive agents in oce-svc** (user, 2026-12-22: "when I configure my channel or slack, or google workspace …
  agents can work proactive? before I reach Agent, agent will send me the notify things"; "proper independent service").
  1. **Channels** per namespace: Slack, Google Chat, or a signed webhook to any service. Secrets are write-only.
  2. **Schedules**: cron with a time zone, an interval, or once. The agent is asked, and its answer goes to the channels:
     always, or only when it has something to say.
  3. **The tool `notify`**: an agent sends a message by itself during a question or a task. The authz-svc is asked first.
  4. **Events to channels**: an approval or review that waits for a person, a task, a task group or a question that ended.
  5. Nothing is lost by a restart: a message is stored first, then sent, and tried again.
  6. **One command on one computer** installs all of it for a first test through the API. OCE's version is the tested one, not
     `latest` (changes R91.7): on 2026-12-22 a new `latest` refused our installation file.
  7. A product with workspace / team / project / issue / tasks maps on it: project = namespace, issue = task group, task =
     task. Task groups and runs are found again by their `metadata` (the issue).
  8. One way: people answer through `/v1`, not in Slack.

## Original brief (2026-12-16, first prompt)
- Services: work-svc (FastAPI, Postgres, SQLAlchemy, Alembic), context-svc (Neo4j CE + pgvector RAG), oce-svc (OpenClaw, Codex app-server, chat).
  (superseded by R88: OpenClaw Enterprise in place of OpenClaw.)
- Python 3.15.x, JSON-RPC + REST/OpenAPI. Frontend Vite + SolidJS + TS 7 (tsgo) + shadcn + TanStack Query + generated client.
- Fixed statuses: Backlog, Ready, InProgress, Waiting, Hold, Done, Canceled (Hold: R85). Estimation, milestones, views, comments, priority like Linear.
- `NON_AGENTIC` flag shared by work-svc and oce-svc.
- OpenAI key from the user at run time, never committed. Ask before installing global tools. Work only in this folder.
