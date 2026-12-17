# Auth and authorization

## Token check — `app/middleware/token.py`
- An ASGI middleware validates the bearer token on **every** request, except the public list:
  `/healthz`, `/docs`, `/openapi.json`, `/api/v1/config`, `/api/v1/auth/login`, `/api/v1/auth/select-role`,
  `/api/v1/auth/providers`, `/rpc` (internal, never routed by the ingress), `/api/v1/ws` (first-frame auth).
- Valid token → `request.state.principal`. Missing/bad/revoked → 401 before any route runs.
- JWT (HS256) now; providers are pluggable (`local`, `entra`: see below). Agents cannot log in.
- Secrets at start (work-svc `config.py`): the built-in `JWT_SECRET` and an empty `SERVICE_RPC_TOKEN` are allowed
  only with `DOUBLEA_DEV=TRUE` and a local `PUBLIC_URL` (loopback, `*.localhost`); otherwise work-svc refuses to start
  until both are 32+ random chars. `make env` sets `DOUBLEA_DEV=TRUE` and fills `JWT_SECRET` and `SECRETS_KEY`.
- Also public: `/api/v1/auth/entra/{start,callback,redeem}` (each checks its own cookie, state or ticket).
- Claims: `sub` user id, `role` (active login role), `ws` (workspace id or null), `jti`.
  Logout and role switch revoke the `jti` in Redis.

## Microsoft Entra ID (R60) — `app/utils/entra.py`, `features/entra_login.py`
- On only when `ENTRA_TENANT_ID` (a GUID: single tenant), `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET` are set and
  `AUTH_PROVIDERS` has `entra`. Otherwise `/start` says "not set up" and the provider list drops it.
- Authorization code + PKCE (S256), `nonce`, one-time `state` in Redis (10 min, GETDEL), `prompt=select_account`.
  The state is bound to the browser that started it: an HttpOnly `dx_entra` cookie whose hash is in the state record
  (stops login CSRF). Callbacks never echo Microsoft's error text, only fixed messages.
- Entra takes plain http redirect URIs only on `localhost`, so locally the sign-in returns through
  `ENTRA_REDIRECT_BASE` (`http://localhost:8080`): the start route first hops there, then to Microsoft.
  In the cloud it is the https app URL.
- ID token: RS256 against the tenant's JWKS, exact `iss`, `aud` = client id, `nonce`, `tid` = our tenant, needs `oid`.
- Who: `users.external_id = "<tid>:<oid>"`, never email or UPN. First sign-in links an existing user only by a
  verified email (`xms_edov` optional claim true, not a guest). Never creates users. Inactive users and agents refused.
- App result: `<PUBLIC_URL>/auth/callback?t=<ticket>` (or `?error=cancel|failed|denied`). The SPA posts it to
  `POST /api/v1/auth/entra/redeem {ticket}` → the same `LoginOut` as `/auth/login`. The ticket lasts 60 s, works once,
  and only with the `dx_app_bind` cookie set on the app host at start, so a shared link logs no one in. No token in URLs.
- Follow-up: a unique index on `users.external_id` (needs a migration).

## No agent console (R88)
The OpenClaw console gate (R42: `/console-auth/*`, the `dx_console` cookie, Cedar `openclaw.console`) was removed
with OpenClaw in R88 step 1. The app's own sign-in above stays. A console for OpenClaw Enterprise comes with R88
step 3 ([plan](../aidlc-docs/construction/plans/r88-openclaw-enterprise.md)).

## Roles
| Role | Kind | Stored in | Can |
|---|---|---|---|
| `platform_admin` | login role | `users.is_platform_admin` | Platform console: create/list workspaces, manage users. Not workspace content. |
| `workspace_admin` | login role | `workspace_members.role` | Everything in that workspace. |
| `member` | login role | `workspace_members.role` | Read the workspace; create teams; create projects in any team of the workspace (R81); work in teams they belong to. |
| `guest` | login role | `workspace_members.role` | Read + comment. |
| `team_owner` | contextual | `team_members.role = owner` | Creator of the team. Edit team, invite members (people or agents), assign project leads. (Creating projects is open to every workspace member, R81.) |
| `project_lead` | contextual | `project_members.role = lead` | Edit the project, its milestones and its issues. |
| `agent` | kind | `users.kind = agent` | An AI agent. A member like a person, never an admin. Tools per `agent.cedar`. |

Login roles are what the role picker shows (one per workspace + platform admin).
Dev user with two login roles: platform_admin + workspace_admin → role picker.

## Authorization — Cedar decides everything (R22)
Files: `services/work-svc/policies/` — `schema.cedarschema` + one `.cedar` file per role.
Python (`app/middleware/authz.py`, `cedar.py`) only maps rows to entities and asks; it holds no rules.

| PARC | In DoubleA |
|---|---|
| **P**rincipal | `User` (person or agent). Parents: the `Role` entities it holds (`Role::"member"`, `Role::"team_owner"`, `Role::"agent"`, …), the active `Workspace`, its `Team`s and `Project`s. Attrs: `owner_of`, `lead_of`. |
| **A**ction | `DoubleA::Action::"issue.update"` etc., grouped: `read`, `create`, `work`, `manage`, `platform`, `agentic`, `tools.read/write/run`. Policies name groups. U4 added `workspace.read`, `repository.read` (read), `settings.manage`, `repository.manage` (manage, workspace admins) and `tool.context_read` (tools.read: agents reading context-svc). |
| **R**esource | `Platform`, `Workspace` > `Team` > `Project` > `Issue` / `Artifact`. Each lists its whole parent chain. |
| **C**ontext | `workspace` (from the token), `agentic` (`NON_AGENTIC` off). |

| File | Rule |
|---|---|
| `guards.cedar` | forbid: anything outside the active workspace (tenant boundary); all agentic actions and all agent requests when `NON_AGENTIC=TRUE`. |
| `platform_admin.cedar` | console actions on `Platform`. |
| `workspace_admin.cedar` | everything in the workspace (not agent tools). |
| `member.cedar` | read workspace, create teams/labels/views, work in own teams, comment, use agents. |
| `team_owner.cedar` | everything on owned teams and their content. |
| `project_lead.cedar` | own project, milestones, its issues. |
| `guest.cedar` | forbid create / work / manage / agentic. |
| `artifact.cedar` | artifact read by team or project membership (R13). |
| `agent.cedar` | agents: no admin (but `team.create`, and `project.create` in their own teams, R86); artifacts on own teams' issues; read tools anywhere, write tools in own projects; exec/shell/spawn denied. |

- Routes: `await authz.check(db, p, "issue.update", authz.issue(i, t))` → 403 on deny.
- Lists: `authz.keep(db, p, "artifact.read", rows, authz.artifact)` filters in one batch call.
- Speed: schema and policy set parsed once; checks batched (`is_authorized_batch`); ~0.1 ms per check.
- Tests: `make test` (`services/work-svc/tests/test_cedar.py`, every role + agents, no db).
- Change a rule = edit a `.cedar` file + a test case. Startup refuses invalid policies.

## Agents (R23, R24)
- Agents are rows in `users` (`kind = agent`, `agent_key`), members through the normal member tables.
- Create: UI → work-svc `PUT /api/v1/agentic/agents` (Cedar `agent.manage` on the workspace, or `agent.create` on
  each team it joins: team owners for their own teams, R46) → reserve the `users` row (unique key, 409) → home
  workspace member, name and teams (flushed) → oce-svc `agents.upsert {agent, workspace_id, created_by, new}` **last**
  (registry, prompt version, the agent's own Agent in OpenClaw Enterprise, R90; `new: true` for a key that had no
  agent user until now) → commit. If oce-svc says no, the
  request rolls back: the agent exists in work-svc, oce-svc and OCE, or nowhere (503 with oce-svc's own sentence
  when OCE did not take the agent, 400 when OpenAI is not set up). A body with `create: true` never edits: 409 when
  an agent of this workspace already has the key. If the request fails after oce-svc took a new agent, work-svc calls `agents.disable`
  (best effort) and oce-svc's reconcile repairs the rest from the RPC `agents.home`. Team owners can invite agents into their teams like people; member invites to a workspace refuse agents (409) and the reserved `@agents.doublea.local` addresses (422), and member removal refuses agents (409: disable them instead), so an agent's only memberships come from the agents routes. `DELETE …/agents/{key}` disables: `users.is_active = false`, then oce-svc `agents.disable {key, workspace_id}` (the Agent leaves OCE), then commit; it also succeeds when oce-svc is not reachable or has no row for the key (the reconcile does oce-svc's part later).
- Update: team owners only agents they created, still on at least one team they own; `agent.create` on every team
  they add. Unticked teams are removed where the caller decides (admins: any team; owners: their own), so a team the
  owner cannot change stays and may come back unchanged in the form; owners must still be on one of its current
  teams (adding one of theirs does not win it back). Keys are global, so an agent has one **home workspace**: its
  first membership. Every agent route looks agents up at home only (`agents.find`), so a later membership (say, an
  invite by its email) gives that workspace no control; a key at home elsewhere is "taken" (409). A new key is
  reserved (users row) before oce-svc's registry is written, so two creates of one key cannot overwrite each other. Only admins bring back a disabled agent (their
  save re-enables it). Disable needs control of every team the agent is on (owners) or `agent.manage`. The UI reads
  `can_edit` / `can_disable` from the server. No agent is built in (R89): a workspace starts with none and
  `GET /agents` writes nothing. The key `orchestrator` is reserved: create, edit and disable answer 409, and it
  cannot be proposed. **Who may design agents (R32, R90):** only a workspace admin (`agent.manage`) sets "May design
  new agents" (`can_propose_agents`) on an agent; true or false from anyone else → 403, and a team owner's edit
  keeps the stored value. That agent gets the tool `agents_propose` while Cedar gives it `context_read`; it still
  cannot create anything. An accepted agent never gets the flag by itself. A Cedar action of its own for this is a
  later step. Accepting a proposal never replaces an existing agent (409); a proposal naming teams that are not in
  the workspace cannot be accepted (422) but can be rejected. The proposal is marked accepted before the commit, so a
  failure leaves nothing half done.
- Chats from the sidebar (runs with no issue) are private: who started them, or `agent.manage`. Runs on an issue
  follow `issue.read`.
- A conversation is bound to the person (R90 review): oce-svc gives a run only the earlier turns that the same
  person started, the OpenClaw Enterprise session is per person, and a `conversation` sent to `POST /agentic/runs`
  is stored as `<caller id>:api:<value>`. So a member who guesses another person's conversation string reads
  nothing of that chat.
- Agent knowledge tools (R90): `knowledge_search` and `graph_neighbors` need Cedar `tool.context_read`, and
  context-svc asks Cedar again with the agent as principal. The check is per workspace, not per team (a known
  limit, as for `context_issue`).
- An agent's model key never leaves the server side: the OpenClaw Enterprise Agent reads it from the workspace's
  Credential Source, and oce-svc masks it in every error text, event and log line of a run.
- Saved chats (R82, `agent_chats`): only their creator, in the active workspace; anyone else gets 404 (admins too).
  Starting a turn, the models list, chat files and voice need `agent.use`; skill edits need `agent.manage`. A chat's
  scope, issue and task must be readable by the creator (404); when that stops, the chat no longer shows them.
  `approval: auto` approves only what Cedar already allows the agent (the same `rules` go to oce-svc); `ask` also
  stops before each write tool (`issues_comment`, `artifacts_save` and the R86 writes below) until the person
  answers. Voice keeps the
  OpenAI key on the server and hands the browser only a 5-minute Realtime secret.
- Codex task threads (R87): reading a thread needs `issue.read`; talking to it (steering the live run or starting
  the next one) needs `issue.update` and `agent.use`, and the code agent needs `tools.run` + `tools.write` on the
  project, like any code run. Assigning an issue or task to a code agent starts its run with the assigning person
  as starter (R86: agent AND person). Assignments made by agents start nothing. Code runs sit behind two walls: the
  container (no capabilities, read-only image, seccomp = Docker default + user namespaces) and Codex's bubblewrap
  sandbox (writes only in the repo, network per harness). The OpenAI key is held in Codex's memory only.
- `web_search` (R87) is Cedar's `tool.web_search` (in `tools.read`); oce-svc runs it with the workspace key, so it
  works with the sandbox network off and every call is a run event.
- Rules: Cedar answers for the agent as principal. `authz.rules` (REST `/agents/{key}/rules`, JSON-RPC
  `authz.rules`) returns `tools_allow`, `tools_deny`, `actions`. work-svc sends them with every oce-svc call.
- **Run token** (R33): per run, work-svc mints a JWT `typ=agent_run` (`sub` agent, `ws`, `run`, `by` the person who
  started it (R86), `project?`, `issue?`; 30 min, 60 for code runs; `app/utils/run_tokens.py`). It only names the agent; agent tool RPCs
  (`issues.get/list`, `issues.add_agent_comment`, `artifacts.create`, `secrets.run_credentials`) turn it into the
  agent as Cedar principal and ask Cedar on every call. The agent must still be an active workspace member. It is
  never put in a prompt, an event, or the Codex sandbox.
- Agents may run code (`tools.run`) and write (`tools.write`) only in projects they are members of, and code only
  runs in oce-svc's per-run sandbox container (policies/agent.cedar).
- **A member's work through an agent (R86)** — `features/agent_actions.py`: create teams, projects, issues, tasks;
  update issues and tasks. **Each write is allowed only when Cedar allows it for the agent AND for the person who
  started the run** (`by` in the run token, loaded with their workspace role now; gone or disabled → refused), both
  on the real resource. So nobody gets more through an agent than they have: a guest's chat cannot create issues,
  and an agent cannot work in a team it is not in. Comments check the person too (`issues.add_agent_comment`, when
  the token has `by`). The writes then run the same route code people use, with the agent as actor (activity rows,
  realtime events, notifications). A team an agent creates is owned by the person; the agent joins as a member.
  Agents create projects only in their own teams (`agent-project-own-team`), never delete (no tool; to drop an issue
  they set Canceled) and never administer (`agent-no-admin`: team settings, members, labels, views, leads,
  milestones). `authz.rules` reports `project.create`, `issue.create`, `issue.update`, `task.write` when allowed on
  at least one team / project / issue of the run's scope (probe issues per project); propose runs drop them.

## Artifacts (R13)
Agent outputs on issues/tasks. `visibility = team` → team members; `project` → project members.
workspace_admin and the team owner see them too. Guests never. Never public.
