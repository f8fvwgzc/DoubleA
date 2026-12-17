# Plan U4 add-on — GitHub repositories per project (R76)

Written by the context-svc session (2026-12-17) from the user's ask and a mapped + skeptic-checked read of the code.
Each session builds only its part and updates its own specs in the same change (AGENTS.md: spec and code agree).
The user cannot reach the real GitHub App from this machine: every part is tested with a fake GitHub.

## What the user asked (decisions confirmed by the user)
1. Organization settings: the admin enters **App ID, Installation ID, private key (PEM)** — all three; saving
   "just connects". Default (context-svc session): saving never fails because GitHub is unreachable; it saves, then
   shows the connection status.
2. A **project settings dialog** lists the repositories the installation can access; the user connects one to that
   project. That reaches context-svc, which indexes it.
3. **A repository can serve several projects** (monorepos). **Admins, owners of the project's team and the project's
   lead** may list and connect.

## Fences (who edits what)
| Session | Files |
|---|---|
| work-svc handler | `services/work-svc/**` (models, migration, schemas, features/settings.py, features/repos.py or a new features/project_repos.py, utils/github.py, features/sync.py, features/agent_rpc.py, policies, tests), `specs/api.md`, `specs/data-model.md`, `specs/auth.md`, `specs/github-app.md` |
| frontend handler | `frontend/src/components/custom/org/GitHubAppCard.tsx`, `RepositoriesCard.tsx`, `ConnectRepoForm.tsx`, new `frontend/src/components/custom/project/*`, `frontend/src/pages/ProjectPage.tsx` (gear button), `src/api/keys.ts`, `src/api/queries|mutations`, `AppShell.tsx` (mount), `specs/frontend.md` |
| context-svc | `services/context-svc/**`, `specs/context-svc.md` |

## Contract

### work-svc — data
- New table `work.project_repositories(project_id FK projects ON DELETE CASCADE, repository_id FK repositories
  ON DELETE CASCADE, created_by FK users ON DELETE SET NULL, created_at, PK(project_id, repository_id))` via
  `make migrate-new m="project repositories"` (head today: `bd23acbdca74`). `repositories` keeps its unique key
  (workspace, provider, full_name): one row per repo per workspace, many projects.
- `RepositoryOut` gains **`project_ids: list[uuid]`** (sorted; `[]` when none). It must be present in **every**
  repository event (`created`, `updated` sync / status / link changes), in `sync.events` snapshots and in
  `sync.export` kind `repository`: context-svc replaces the Repository→Project edges from this list.
- Connecting through a project sets `installation_id` and `default_branch` from the installation list, and
  `full_name` exactly as GitHub spells it (the token lookup in `secrets.github_token` is case-sensitive).
  `team_id` = the project's team on create only (never from the body).

### work-svc — Cedar
`action "repository.connect" in ["manage"] appliesTo { principal: User, resource: Project, context: Ctx };`
Checked with `authz.project(pr, t)` after `access.project`. Allowed: workspace_admin, team owner (team-owner-content),
**project lead (add to `project_lead.cedar`)**. Denied: members, guests, agents, other workspaces. Not in the
`agentic` group (works with NON_AGENTIC=TRUE). Tests in `tests/test_cedar.py` for each role.

### work-svc — GitHub (key and tokens stay in work-svc)
- `utils/github.py`: `check_app(creds)` → `GET /app` (app JWT: proves id + key) and
  `GET /app/installations/{installation_id}` → `{app_slug, account_login, repository_selection}`;
  `installation_token(creds, {"metadata": "read"})` → `POST /app/installations/{id}/access_tokens` **without**
  `repositories` (whole installation), cached under its own key (not the per-repo key);
  `list_installation_repos(creds)` → `GET /installation/repositories?per_page=100&page=N` until `total_count`,
  returns `[{full_name, private, default_branch, archived}]`. One helper `github_creds(db, ws_id)` (workspace secret,
  else `.env`) shared by the routes and `secrets.github_token`.
- `PUT /api/v1/workspaces/{ws}/settings/github-app` (`settings.manage`): `installation_id` **required**; PEM parse
  error → 422 as today; save; then `check_app` and return the result in `SettingsOut.github_connection:
  {ok: bool, app_slug?, account_login?, error?, checked_at}` — **an unreachable or refusing GitHub does not refuse
  the save**. `POST /api/v1/workspaces/{ws}/settings/github-app/check` re-runs the check (same shape).

### work-svc — routes (all on the Project; tenant from the loaded project, never from the body)
| Route | Cedar | Result |
|---|---|---|
| `GET /api/v1/projects/{id}/github/repositories` | `repository.connect` | `[GitHubRepoOut {full_name, private, default_branch, archived, repository_id: uuid?, linked: bool}]`; 409 "GitHub App is not configured (Organization settings → GitHub App)"; 502 on a GitHub error (message only, never a token) |
| `GET /api/v1/projects/{id}/repositories` | `project.read` | `[RepositoryOut]` linked to the project |
| `POST /api/v1/projects/{id}/repositories` body `{full_name}` | `repository.connect` | 201 `RepositoryOut`. `full_name` must be in the installation list (no arbitrary repos). New row → link + event `created` (context-svc indexes). Existing row → link + event `updated` with `changes {"project_linked": "<project id>"}` (no re-index). Already linked → 200 as is |
| `DELETE /api/v1/projects/{id}/repositories/{repo_id}` | `repository.connect` | 204; removes the link only, event `updated` with `changes {"project_unlinked": "<project id>"}`; the row stays (other projects, Organization list) |

`events.commit` for every change (activity row + Redis frame + context-svc push), `data` = full `RepositoryOut`.

### work-svc — run credentials (oce-svc write tokens)
`secrets.run_credentials` (`features/agent_rpc.py:137`) must require the repository to be **linked to the run's
project** (`project_repositories`), not only the same team (today a repo with `team_id` NULL passes for any project).

### frontend
- `GitHubAppCard`: App ID, Installation ID (required) and PEM; prefill App ID / Installation ID from settings; show
  `github_connection` (ok + account, or the error) and a "Check connection" button. Not inside `<Agentic>`.
- New `components/custom/project/ProjectSettingsDialog.tsx` (Solid; opener signal, mounted once like
  `NewIssueDialog`) with a Repositories section: linked repos (status, sync, unlink) and "Add from GitHub" — a
  searchable list from `GET /projects/{id}/github/repositories`, fetched only while open, short staleTime, **not
  persisted** to IndexedDB; Connect → `POST /projects/{id}/repositories`; errors as toasts; 403/409 shown plainly.
- Gear button in the `ProjectPage` header, shown for `can('repository.manage') || teamRole(team) === 'owner' ||
  leads(project)` and never for `readOnly()` (UI hint only; Cedar decides). Organization `RepositoriesCard` shows the
  linked project names; its free-text GitHub connect goes away (local folders stay for dev).
- After the work-svc routes land: `cd frontend && npm run api:sync`; files ≤ 200 lines; never edit `ui/` or `api/gen`.

### context-svc (done in this session)
- Ontology: `edge RepositoryOfProject: Repository -> Project @via(project_ids)` (many; replaced from each event).
- Indexing starts on `created` or `sync_requested`, as today; link changes only update edges. A queued job is
  reported `pending` (so a Sync survives a restart); `pending`/`indexing` rows are picked up again at startup
  (a run that never finishes: 3 times, then `error`). A deleted repository is never written back.
- Agent reads `context.propose`, `code.symbol|callers|callees|affected` take `project_id`; `context.issue` lists
  the project's repositories.
- Tests with a fake GitHub (tarball, head commit) and a fake work-svc (token, status).

## Verify
- [ ] work-svc: Cedar tests for `repository.connect`; `test_github.py` with MockTransport: `check_app` ok/401/404,
      installation token body has no `repositories`, listing pages across 2 pages, cache separate from `repo_token`;
      route logic for link/unlink events (with `project_ids` in data)
- [ ] frontend: `npm run check`; in the browser with `GITHUB_API_URL` pointing at a fake server (or the user's App)
- [x] context-svc: mapping, ingest trigger, fake-GitHub job, restart resume (bounded), delete races, project scoping, ontology tests
- [ ] End to end with the user's real App (App ID, Installation ID, PEM) — not possible on this machine
