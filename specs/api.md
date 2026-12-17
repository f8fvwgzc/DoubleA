# API conventions

> **Planned (U7):** the work-svc route table and shared models are in [work-svc-api.md](work-svc-api.md); realtime (outbox, sequencer, hub, frames) moves to [events-outbox.md](events-outbox.md).

## REST (UI → work-svc)
- Prefix `/api/v1`. JSON. Errors: FastAPI `{"detail": ...}` with 401/403/404/409/422.
- OpenAPI at `/openapi.json`. The frontend client is generated from it with **Hey API openapi-ts**
  (pinned, run through `pnpm dlx`, no install): `frontend/openapi/work-svc.json` → `frontend/src/api/gen/`
  (types, one SDK function per route named after the FastAPI route function, and the fetch client,
  bundled in, no runtime dependency). Settings: `frontend/openapi-ts.config.ts`. `src/api/gen` is never
  edited by hand and never hand-write request types.
  - `npm run api:update` dumps the spec from work-svc's app (no server needed); `api:generate` runs
    codegen; `api:sync` does both (`make openapi` = `api:sync`); `api:check` fails if either is stale.
  - Fields with a server default are typed as required (they are always in responses).
- PATCH sends only changed fields (`exclude_unset`). The response is the full updated object, so the
  client can replace its cache entry.

## JSON-RPC 2.0 (service ↔ service)
- `POST /rpc` on every service. Library: `libs/common/doublea_common/jsonrpc.py`.
- Method names `area.verb` (`issues.get`, `graph.apply`). Error codes: `-32003` denied/disabled, `-32004` not found.
- work-svc methods for oce-svc and agents (every call checked by Cedar with the agent as principal):
  `authz.policies` (schema + .cedar files), `authz.rules(agent_id, workspace_id, project_id?)`,
  `authz.check(agent_id, action, resource_type, resource_id)`. Agent tools take a run token, never an
  `agent_id`: `issues.get`, `issues.list`, `issues.add_agent_comment`, `artifacts.create`,
  `secrets.run_credentials` (R33; agent_rpc.py). For oce-svc's reconcile (R90): `agents.home {workspace_id?}` →
  `[{key, workspace_id, user_id, is_active}]`: every agent user with its home workspace (its first membership),
  committed rows only, never the reserved key `orchestrator`; `-32003` when NON_AGENTIC=TRUE. A member's work (R86; agent_actions.py): reads `teams.list`,
  `teams.get(team_id)`, `projects.list(team_id?, query?)`, `tasks.list(issue_id)`; writes
  `teams.create(name, key, description?)`, `projects.create(team_id, name, description?, status?, priority?,
  start_date?, target_date?)`, `issues.create(project_id, title, description?, priority?, estimate?, assignee_id?,
  iteration_id?, milestone_id?, due_date?, label_ids?)`, `issues.update(issue_id, changes)`,
  `tasks.create(issue_id, title, description?, status?, estimate?, assignee_id?)`, `tasks.update(task_id, changes)`.
  `changes` holds only the fields to change (null clears; unknown fields → `-32602`). Every write needs Cedar for
  the agent AND the run's person (`-32003` names which one said no); route errors map to `-32004` (404), `-32009`
  (409), `-32602` (422). Writes publish the same realtime events as the REST routes, with the agent as actor.
- oce-svc: `runs.*`, `agents.*`, `skills.*`, `harness.*`, `agent_proposals.*`, `models.sync` (after an OpenAI settings change), `system.status`; `runs.start` takes a required
  `rules` param (R24); `agents.upsert` and `agents.disable` take the agent's `workspace_id` (R90); `agents.upsert` also takes `new` (true when work-svc has just made the agent's `users` row). Full list: [oce-svc docs/api.md](../services/oce-svc/docs/api.md).

## Repositories, Organization settings, search (REST, work-svc)
| Endpoint | Cedar |
|---|---|
| `GET/POST /api/v1/workspaces/{ws}/repositories` (connect: `github` + `owner/name`, or `local` + folder) | `repository.read` / `repository.manage` |
| `POST /api/v1/repositories/{id}/sync`, `DELETE /api/v1/repositories/{id}` | `repository.manage` |
| `GET /api/v1/repositories/{id}/overview`, `/dependencies` (from context-svc; 503 when it is down) | `repository.read` |
| `GET /api/v1/workspaces/{ws}/settings`, `PUT /settings/github-app`, `DELETE /settings/{kind}` | `settings.manage` (workspace admins) |
| `PUT /settings/openai` (`base_url` + `api_key`; saved only if listing models works), `POST /settings/openai/refresh`, `PUT /settings/openai/models` (enabled models, reasoning efforts `none|minimal|low|medium|high|xhigh|max`, default model — R59; each new model + effort is checked with one tiny `POST {base_url}/responses`: an effort the model does not take → 422 "<model> does not take the effort '<effort>'. It takes: …", nothing saved; an outage never blocks the save; what passed is kept in the secret as `efforts_ok` and forgotten when the key or base URL is saved). After each OpenAI change and `DELETE /settings/openai_api_key`, work-svc asks oce-svc `models.sync` (→ `{"ok": true, …}`), which bumps the workspace's settings generation so every oce-svc process reads the new key and models at once, and carries them to every agent's OpenClaw Enterprise Agent (R90; best effort: the save never fails on it) | `settings.manage`; 403 when NON_AGENTIC=TRUE |
| `GET /api/v1/workspaces/{ws}/search?q=&kinds=&limit=` — context-svc `search.query`, each hit filtered by Cedar; a `Document` hit (an upload's content, shown once) lists only the readable `attachments` and is titled from their names | per hit |
| `GET/POST /api/v1/issues/{id}/attachments`, `POST /api/v1/tasks/{id}/attachments` (multipart `file`, optional `path` for a folder upload; 201 new, **200 + `deduplicated: true`** when the same file is already there, R78), `DELETE /api/v1/attachments/{id}` (the stored object goes with the last upload of that content), `GET /api/v1/attachments/{id}` (download) | `issue.read` / `issue.update` |

work-svc JSON-RPC for services: `sync.head`, `sync.events(since, limit)`, `sync.export(kind, after, limit, workspace_id)`,
`repositories.status`, `files.url(workspace_id, attachment_id)` (5-minute presigned URL + sha256, R77), `secrets.github_token`, `secrets.openai_key` (→ `api_key`, `base_url`, enabled `models` with efforts,
`default_model`: the only models oce-svc may route to, R59; see [plans/u5-model-router.md](../aidlc-docs/construction/plans/u5-model-router.md)). context-svc methods: [context-svc.md](context-svc.md).
Service calls carry `x-service-token` when `SERVICE_RPC_TOKEN` is set.

## Team settings, labels, iterations (REST, work-svc; R83, R84)
- `GET/PUT /teams/{id}/iteration-settings`, `POST .../preview` (periods after change, nothing saved).
- `GET/POST /teams/{id}/iterations`, `PATCH/DELETE /iterations/{id}`, `POST /iterations/{id}/close {destination}`.
- `GET/POST /teams/{id}/labels`, `PATCH/DELETE /labels/{id}`. Reads need `team.read`, writes `team.update`.
- Full table: [work-svc-api.md](work-svc-api.md); rules: [iterations.md](iterations.md). Never called "cycles".

## Agents (REST, work-svc, agentic)
`GET/PUT /api/v1/agentic/agents` (list / create-or-update; PUT needs `agent.manage`, or `agent.create` on every team
the agent joins: team owners, R46; team owners only edit agents they created; `team_ids` replaces the list for the
teams the caller controls, others stay and may be sent back unchanged; a key that exists in another workspace → 409
"taken"; a disabled agent: admins re-enable it, others 409; the reserved key `orchestrator` → 409 "the key
'orchestrator' is reserved: pick another key", on `DELETE` too). A workspace starts with **no agents** (R89): nothing
is seeded, `GET` writes nothing and may answer `[]`; admins and team owners create each one. Every `AgentOut` has
`can_edit` / `can_disable` for the caller (false on an old `orchestrator` row). `GET /api/v1/agentic/agents/{key}` (edit
form: registry fields + `profile`, null when derived from the description), `DELETE /api/v1/agentic/agents/{key}` (disable),
`GET /api/v1/agentic/agents/{key}/rules?project_id=`, `GET /api/v1/agentic/policies` (Cedar files, read-only).

**Every agent is an OpenClaw Enterprise Agent (R90).** `PUT /agents` saves the agent in work-svc, in oce-svc and in
OCE (its own Agent, named by the key, in the workspace's Namespace), or nowhere. oce-svc is called last, before the
commit ([agent-runs.md](agent-runs.md#1-people-create-agents-r23-r46-r89)).

| | |
|---|---|
| `AgentIn` (PUT body), new | `model: string \| null`, `effort: string \| null`: the agent's own model and effort. null or `""` = the workspace default; not sent = keep the stored value. `can_propose_agents: boolean \| null`: "May design new agents"; null or not sent = keep. `create: boolean \| null`: true = "+ New agent", never an edit (409 when an agent of this workspace has the key); null or not sent = create or edit |
| `AgentOut`, new | `oce: {state, synced, reason} \| null`. Set only in the answer of `PUT /agents` and of accept; null in lists. `state`: `absent` \| `stopped` \| `deploying` \| `running` \| `failed`. `synced: false`: saved in DoubleA, OCE is updated when it is back (`reason` says why) |
| `AgentDetailOut` (`GET /agents/{key}`), new | `model`, `effort` (null = default), `can_propose_agents` |
| 400 | `oce-svc: …`: OpenAI is not set up (for a new agent), or a model or effort that is not enabled |
| 403 | `Cedar denied 'agent.manage' (only workspace admins set 'May design new agents')`: `can_propose_agents` true or false from a caller without `agent.manage` |
| 409 | the key is taken, reserved, or used in another workspace. With `create: true` also `'<key>' is taken: pick another key` when an agent of this workspace (active or disabled) already has it; accept a proposal always creates |
| 503 | OCE did not take a new or re-enabled agent (down, busy, refused); nothing was saved. The text is oce-svc's own sentence, for example `OpenClaw Enterprise is still working on this workspace: the agent was not created` (fallback when it is empty: `OpenClaw Enterprise is not reachable: the agent was not created`). An edit that oce-svc could not check answers 503 `oce-svc: <reason>` |

`DELETE /agents/{key}` disables in work-svc and oce-svc and takes the Agent out of OCE; it succeeds when OCE is
down, and also when oce-svc is not reachable or has no row for the key (oce-svc's reconcile does its part later). `GET /api/v1/agentic/status` → oce-svc `system.status` for the caller's
workspace: `{oce: {connected, occ_url, health, installation_id?, console_url, namespace: {id, name} | null}, slots:
{max, running}, models, agents: [{key, name, model, effort, agent_id, namespace_id, state, reason, revision, error,
in_flight, last_used_at, console_url}], sandbox_image, openai_key_fallback, workers}`
([oce.md](../services/oce-svc/docs/oce.md#status)). One item per active agent; `console_url` opens the OCE Console
on the workspace's Namespace.

Agent proposals (R32, R90): an admin ticks "May design new agents" on an agent; that agent can propose agents in a
chat. `GET /api/v1/agentic/agent-proposals/designer` → `{agent_key}`: the oldest active agent with the flag that
can chat, or 409 `No agent may design agents yet: tick 'May design new agents' on an agent`.
`GET /api/v1/agentic/agent-proposals`, `POST …/agent-proposals/{id}/accept|reject`
(accept runs the normal create, so the same 400 / 503 apply and the answer has `oce`; the new agent never gets the
flag; accept on a key that already exists → 409, never a replace; teams not in the workspace → 422, reject still
works). `POST …/agents/enhance-prompt` with a `key` needs that agent in the caller's workspace (404); it is one
direct OpenAI call (no OCE Agent) and answers 503 with a reason when OpenAI refuses or does not answer.

## Agent runs (REST, work-svc, agentic; R35, R55)
Chat, propose and plan runs go to the agent's own OpenClaw Enterprise Agent (R88, R90; built, not yet run live).
The model and effort are the agent's: `model` / `effort` in a run or chat request are only reported for these runs.
When OCE is not configured or not reachable, the Agent cannot start, or every agent slot stays busy for 5 minutes,
the run ends `failed` with a readable reason ([oce.md](../services/oce-svc/docs/oce.md#errors)). Code runs (Codex)
are unchanged. A `conversation` sent to `POST …/runs` is stored as `<caller id>:api:<value>`: it is the caller's own
label and can never name a chat, and a run only gets earlier turns that the same person started.

| Route | What |
|---|---|
| `POST /api/v1/agentic/runs` | `{agent_key, kind: chat\|propose\|plan\|code, message?, issue_id?, task_id?, conversation?, repository_id?, model?, effort?}` → 202 `{run_id, status, runner, stream}` |
| `GET /api/v1/agentic/runs?issue_id=&agent_key=&status=` | runs the caller may see: issue runs by `issue.read`; runs without an issue (sidebar chats) only by who started them, or `agent.manage` (others get 404 on every run route) |
| `GET /api/v1/agentic/runs/{id}` | one run (status, model, effort, output, result, pending approvals) |
| `GET /api/v1/agentic/runs/{id}/stream` | SSE, resumable with `Last-Event-ID` / `?since=` ([events](../services/oce-svc/docs/runs.md#events)) |
| `POST /api/v1/agentic/runs/{id}/control` | `{action: stop\|pause\|resume}` (starter or `agent.manage`) |
| `POST /api/v1/agentic/runs/{id}/messages` | `{text}`: insert a message into the live run |
| `POST /api/v1/agentic/runs/{id}/approvals/{approval_id}` | `{decision: accept\|acceptForSession\|decline\|cancel}` |

Older entry points are runs too: `POST …/issues/{id}/propose-tasks?agent_key=` (propose run, waits up to 180 s; `ProposeOut
{agent_key, tasks}` names the agent used; 502 the run failed, 504 "the agent is still starting or working: try
again in a minute" when it is not done yet), `POST …/issues/{id}/accept-tasks` (`{agent_key?, tasks}`), `POST
…/tasks/{id}/execute?agent_key=&repository_id=` (code run, 202 + stream), `POST …/chat` (chat run, below).

**Which agent (R89).** No agent is built in, so no route assumes a key. These routes, `ChatIn.agent_key` and the
first codex-thread message take the key the caller sends (a wrong key → 404). Without one, work-svc picks
(`features/agent_pick.py`) among the workspace's active agents that oce-svc also has as `active`, oldest first:

| Job | Pick |
|---|---|
| code (run a task, first codex-thread message) | the first agent on a Codex harness (`runner: codex`), else the first agent |
| chat | not a Codex agent: the first whose harness has `output: text`, else the first that fits |
| propose (propose-tasks, accept-tasks) | not a Codex agent: the first whose harness has `output: json`, else the first that fits |

The key `orchestrator` is never picked. Nothing to pick → 409 `No agent yet: create one in Organization settings →
Agents`; agents exist but all are disabled → 409 `Every agent is disabled: enable one or create one in Organization
settings → Agents`. Only Codex agents, for chat or propose → 409 `No agent can chat yet: create one with a chat or
plan harness in Organization settings → Agents` (or `No agent can propose tasks yet: …`); a caller may still name a
Codex agent, and oce-svc then runs it on `chat-safe` / `plan-safe`. `POST …/runs` and `POST …/voice/realtime` always
need `agent_key`.

Cedar comes first: propose-tasks checks `agent.use` in the caller's workspace and on the issue before it picks, so a
refused caller gets 403 and learns no agent key. A saved chat keeps its agent; when that agent was disabled or
removed and the turn sends no `agent_key`, the server picks again and saves the new key on the chat. A Codex thread
keeps its last agent the same way: when it is gone, the given key is used, else a pick. Naming a disabled agent →
409 `agent '<key>' is disabled: pick another agent or enable it`. `accept-tasks` should send back
`ProposeOut.agent_key`; without it the server picks again, which may name another agent.

## Agent chats (REST, work-svc, agentic; R82)
Saved chats for the /agents chat page. A chat is **private to who made it**: anyone else, admins too, gets 404.
`number` counts per person per workspace and is the URL id (R79). While OpenClaw Enterprise is not connected, or
the agent's Agent cannot start, a chat turn ends with an `error` frame saying so.

| Route | What |
|---|---|
| `POST /api/v1/agentic/chat` | `ChatIn` `{message, agent_key?, chat_id?, model?, effort?, skills?, approval: ask\|auto?, scope? {team_id, project_id, iteration_id}, issue_id?, task_id?, attachment_ids?}`. No `chat_id` → a new chat, titled from the first message (≤ 60 chars); with no `agent_key` it gets the workspace's first agent that can chat (R89, above; none → 409), and an existing chat keeps its agent. Settings sent are saved on the chat. SSE: `started` {agent, run_id, chat {id, number, title}} first, then `deploying` {agent_key, name, model, effort, reason: waiting\|starting} (R90: the agent's OCE Agent waits for a free slot or starts; at most once per reason, before the first `delta`), `approval` {run_id, approval_id, tool, summary}, `delta`, `done`/`error`; `: ping` keep-alives. The saved message is the run's whole answer: `run.finished` carries 20,000 characters at most, so a longer answer is read once from oce-svc `runs.get`. Old `conversation_id` (unsaved chat) still works; with any new field → 422 |
| `GET /api/v1/agentic/agent-chats?limit=&offset=` | my chats: pinned first by `pin_order`, then newest |
| `GET …/agent-chats/{id}`, `GET …/agent-chats/by-number/{n}` | one chat with its messages (and their attachments) |
| `PATCH …/agent-chats/{id}` | `{title?, pinned?, agent_key?, model?, effort?, skills?, approval?, scope?}` |
| `PUT …/agent-chats/pins` | `{ids}`: the pinned chats in order; chats left out are unpinned |
| `DELETE …/agent-chats/{id}` | 204; its runs stay |
| `POST /api/v1/agentic/chat-attachments` | multipart `file`, before the chat exists; same 20 MB limit and storage as issue files; sent once with `attachment_ids` (again → 409) |
| `GET /api/v1/agentic/models` | the workspace's enabled R59 models `{models: [{id, efforts, default_effort}], default_model}`; nothing secret; empty when OpenAI is not set up |
| `GET/PUT /api/v1/agentic/skills`, `DELETE …/skills/{key}` | the skill registry (`SkillOut`/`SkillIn`); edits need `agent.manage` |
| `POST /api/v1/agentic/voice/transcribe` | multipart `file` (≤ 25 MB), optional repeated `languages` (ISO 639-1) → `{text}` |
| `POST /api/v1/agentic/voice/realtime` | `{agent_key, chat_id?}` → `{client_secret, expires_at, model, calls_url}`, `Cache-Control: no-store`. A short-lived OpenAI Realtime secret; the browser posts its SDP to `calls_url` (`{workspace base_url}/realtime/calls`: the key works only where it was minted). The session has one tool, `ask_agent {request}`: the page sends that request as a chat turn |

Checks: `model`/`effort` must be enabled in R59 settings (422); `skills` must be registry keys (422); `scope`
team/project/iteration, `issue_id` and `task_id` must be readable by the caller (404) and fit together (422);
`attachment_ids` must be the caller's own. `approval: auto` approves only tools Cedar already allows the agent;
`ask` (the default for new chats) stops before `issues_comment` and `artifacts_save` and sends an `approval`
frame, answered with `POST …/runs/{run_id}/approvals/{approval_id}`. Voice uses the workspace OpenAI key (or
the `.env` fallback) on the server; with none → 400 "configure OpenAI in Organization settings". The key is
never returned or logged. Chat changes go to the owner only, on the user channel:
`{"type":"agent_chat","action":"created|updated|deleted|pins","id":…,"data":{…AgentChatOut}}`.
All of it is 403 when NON_AGENTIC=TRUE.

## Codex task threads (REST, work-svc, agentic; R87)
Each task (or an issue without a task) has one Codex thread: one clone, branch and Codex session that survive
between code runs ([codex.md](../services/oce-svc/docs/codex.md#task-threads-r87)). Code agents are agents whose
harness runs on Codex (`runner: codex`, for example `code-sandboxed`). None is built in (R89): someone creates it.

| Route | What |
|---|---|
| `GET /api/v1/agentic/tasks/{id}/codex-thread`, `GET …/issues/{id}/codex-thread` | `CodexThreadOut {key, kind: task\|issue, label, agent_key, live_run_id, branch, pull_request, runs: [{run_id, number, agent_key, status, message, output (500 chars), error, by, created_at, finished_at}]}`, runs oldest first. `issue.read` |
| `POST …/tasks/{id}/codex-thread/messages`, `POST …/issues/{id}/codex-thread/messages` | `{text, agent_key?}` → 202 `{mode: steer\|start, run_id, number, stream}`. A live run → the text steers it (`turn/steer`); otherwise a new code run resumes the thread with only that text (the thread's agent and repository; the first time `agent_key`, else the workspace's code agent as picked above (R89; none → 409), and the team's only ready GitHub repository). `issue.update` + `agent.use`; the agent needs `tools.run` + `tools.write` on the project (403). A run that is still queued → 409 |

**Assigning starts the work:** when a person saves an issue or task whose new assignee is a code agent, work-svc
starts a code run on that thread at once (issue: its tasks are listed in the first message). Best effort: the
assignment is saved even when Cedar, the OpenAI key or a busy thread refuses the run (logged). Assignments made by
agents (R86 tools) start nothing. `POST …/tasks/{id}/execute` also runs on the task's thread now.
Agents also have `web_search` (OpenAI's hosted search through oce-svc, Cedar `tool.web_search`). 403 when
NON_AGENTIC=TRUE.

## Realtime
Every write appends one row to `activity_log` (its `id` is the **sync_id**) and publishes it.

| Transport | Endpoint | Auth |
|---|---|---|
| SSE | `GET /api/v1/stream?ws=<id>&since=<sync_id>` | `Authorization: Bearer` (client uses fetch streaming, not EventSource). Frames: catch-up events, then `ready`, then live; `: ping` comments when quiet. Cedar `workspace.read`. |
| WebSocket | `GET /api/v1/ws` | first frame `{"type":"auth","token":"…","ws":"…","since":N}` |
| Catch-up | `GET /api/v1/workspaces/{ws}/sync?since=N` | Bearer |

Event frame (same on both):
```json
{"type":"sync","sync_id":42,"entity":"issue","id":"…","action":"updated","changes":{"status":"Done"},"data":{…}}
{"type":"notification","data":{…NotificationOut}}
```
The client applies `data` straight into the TanStack Query cache, then stores the last `sync_id`.
On reconnect it sends `since` and gets what it missed. Gap too large (> 1000) → `{"type":"reset"}` → full refetch.
