# oce-svc API

> For DoubleA's own services (`/rpc`). **Another project uses `/v1`: [OCE-API.md](OCE-API.md).**

Only work-svc calls oce-svc (and Codex calls `/mcp` from its sandbox). Port **8102** locally. Every route refuses
when `NON_AGENTIC=TRUE` (JSON-RPC `-32003`, HTTP 403). With `SERVICE_RPC_TOKEN` set, `/rpc` and the event stream
need header `x-service-token`.

## HTTP
| Route | What |
|---|---|
| `POST /rpc` | JSON-RPC 2.0 (below). `GET /rpc/methods` lists them. |
| `GET /v1/runs/{id}/events?since=N` | SSE of one run, resumable: `id: <seq>`, `event: <type>`, `data: <json>`; `Last-Event-ID` wins over `since`; `: ping` every 15 s; ends after `run.finished`. See [runs.md](runs.md#events). |
| `POST /mcp` | MCP (streamable HTTP, JSON answers) for Codex. `Authorization: Bearer <per-run bridge key>`. See [runs.md](runs.md#tools). |
| `GET /healthz` | `{ok, non_agentic}` |

## JSON-RPC methods
Errors: `-32003` forbidden / NON_AGENTIC, `-32004` not found, `-32009` conflict, `-32010` no instance holds the
run, `-32012` OpenAI not configured or no model enabled (R59), `-32013` try again: work-svc did not answer or the
settings kept changing (runs), Redis did not answer (`models.sync`), OpenClaw Enterprise did not take a new agent
(`agents.upsert`, R90: nothing is saved), or OpenAI refused or did not answer the prompt improver
(`agents.enhance_prompt`); the message says which; work-svc answers 503, `-32602` bad params.

| Method | Params → result |
|---|---|
| `runs.start` | `run_id, workspace_id, agent_key, agent_user_id, kind (chat\|propose\|plan\|code), input, trigger, rules, run_token, harness_key?` → `{run_id, number, status: queued, runner}` (`number`: the public "Run #12", per workspace, R79). R90: `-32009` when the agent belongs to another workspace, or has no workspace yet ("save the agent again"). On runner `oce` the model and effort are the agent's own; `input.model` / `input.effort` are only reported in `run.started`. `input`: `message`, `model?`, `effort?`, `title`, `description`, `issue`; chat runs (R82) also `approval?` (`ask`\|`auto`), `skills?` (registry keys, merged with the agent's), `scope?`, `task?`, `attachments?` (`[{name, content_type, size, text?}]`). Code runs (R87): `trigger.thread` (task or issue id) + `thread_label` put the run on that task's Codex thread; a second live code run on one thread → `-32009` with `data.run_id`. |
| `runs.get` | `run_id` → run + `approvals` (pending) |
| `runs.by_number` | `workspace_id, number` → same as `runs.get` (R79: the UI shows numbers, never run ids) |
| `runs.list` | `workspace_id, issue_id?, agent_key?, status?, limit? (≤ 200), offset?, viewer?` → runs, newest first (output cut to 500 chars). `viewer`: runs without an issue (private chats) only if this user started them. `thread?`: one task's Codex thread (R87) |
| `runs.control` | `run_id, action (stop\|pause\|resume), by?` |
| `runs.cancel` | `run_id, by?` (= stop) |
| `runs.message` | `run_id, text, by?`: insert a message into a live run |
| `runs.approve` | `run_id, approval_id, decision (accept\|acceptForSession\|decline\|cancel), by?` |
| `runs.events` | `run_id, since` → events after `since` (no SSE) |
| `runs.wait` | `run_id, timeout_s` → the run once finished (or as it is at the timeout) |
| `agents.list` / `agents.get` | `agents.list {workspace_id?}` → every agent, or only the ones whose home is that workspace. `agents.get {key}` → one agent + its current prompt. Rows have `workspace_id`, `model`, `effort` (null = workspace default) and `can_propose_agents` (R90). `agents.get`: `prompt.profile` is null when `save` derived it from the description (so edit forms leave Role empty) |
| `agents.upsert` | `agent {key, name, description?, harness_key?, skills?, profile? \| instructions?, kind?, model?, effort?, can_propose_agents?}, workspace_id, created_by?, new?` → agent + prompt version (new version when the text changes) + `oce: {state, synced, agent_id, namespace_id, reason}`. Writes the registry, then carries the agent to OpenClaw Enterprise (R90, [oce.md](oce.md#agents)). A field that is not sent keeps the stored value (`model`, `effort`, `can_propose_agents`; `can_propose_agents: null` keeps it too); `model` / `effort` sent as null = the workspace default. Errors: `-32602` a bad field, a bad `workspace_id`, or a model or effort that is not enabled; `-32004` unknown harness; `-32009` the key is used in another workspace (an active row; with `new: true` a leftover that is not active moves to the caller); and for an agent that was not active before: `-32012` OpenAI is not set up, `-32013` OCE did not take it ("…: the agent was not created", or "…: the agent was not enabled again" for a disabled one; the registry is put back; work-svc shows the sentence as its 503). `new` (boolean, default false): work-svc has just made the agent's `users` row, so nothing of a registry row that a failed create left is kept: fields that are not sent get their defaults. Another type → `-32602` "new must be true or false". An edit of an active agent always stays saved; `oce.synced: false` then says OCE is updated later |
| `agents.disable` | `key, workspace_id` → the agent row + `oce: {removed, reason}`. New runs are refused at once; its Agent leaves OpenClaw Enterprise now, or later when OCE is down or a run still uses it. `-32004` unknown key, `-32009` the agent belongs to another workspace. work-svc's disable goes on to its commit when this call answers `-32004` or cannot be reached: the reconcile sets the row `disabled` later |
| `agents.prompt_versions` | `key` → versions, newest first |
| `agents.enhance_prompt` | `description, name?, key?, workspace_id?` → `{key, name, description, profile, skills, harness, body, diff}`; nothing saved. One direct OpenAI call with the workspace's key and default enabled model (R90: no OCE Agent, so it works with zero agents), capped at 100 s. `-32012` OpenAI not set up; `-32013` with the reason when OpenAI refuses or does not answer (no credits, wrong key, rate limit, not reachable, too slow, "the model did not return a usable profile: try again") |
| `skills.list` / `skills.upsert` | skill `{key, name, description, body}` |
| `models.sync` | `workspace_id` → `{ok: true, namespace, changed, agents: [{key, model, effort, agent_id, state}], deploying: [key], errors: {key: why}}` (`errors`: agents that OCC refused while the others were synced; `{}` when none). Bumps the workspace's settings generation (Redis `oce:settings-gen:<ws>`), so every oce-svc process reads the settings again, then pushes the key and settings to OpenClaw Enterprise (Namespace, Credential Source, every active agent's own Agent with the new base URL or default model) and waits 10 s at most. It deploys nothing: only running Agents on old values are redeployed, in the background (`deploying`). Always `ok: true` once the generation moved: when OCE could not be synced, `{ok: true, oce: "<why>"}` instead (not reachable, `still syncing in the background`, `not synced: it is retried later`); the reconcile loop retries. work-svc calls it after an OpenAI settings change; never returns the key. `-32013` when Redis does not answer (nothing changed); `-32602` when `workspace_id` is not a uuid. See [oce.md](oce.md#sync). |
| `skills.delete` | `key` → `{key, deleted: true}`; also removed from every agent's skills (`-32004` if missing) |
| `harness.list` / `harness.upsert` | see [harness.md](harness.md) |
| `agent_proposals.list` / `.get` / `.decide` | `workspace_id, status?` / `proposal_id` / `proposal_id, decision (accepted\|rejected), by?`. A model wrote the proposal, so every answer is checked again: only profile fields in their own shape, only skills that exist, only a harness an agent may propose (else `chat-safe`); `body` is `""` when the profile cannot be rendered. The tool `agents_propose` refuses an unknown skill with `-32602` and the list of the ones that exist |
| `system.status` | `workspace_id?` → `{oce: {connected, occ_url, health, installation_id?, console_url, namespace: {id, name} \| null}, sandbox_image, openai_key_fallback, workers, slots: {max, running}, models: [{id, efforts, default_effort, default}], agents: [{key, name, model, effort, agent_id, namespace_id, state, reason, revision, error, in_flight, last_used_at, console_url}]}`. `agents`: one item per active agent of that workspace (`[]` without a workspace or while OCE is not connected); `state`: absent \| stopped \| deploying \| running \| failed. `console_url`: links into the OCE Console on the workspace's Namespace. No key ever ([oce.md](oce.md#status)) |

## What oce-svc calls
- work-svc `/rpc`: `secrets.openai_key(workspace_id)` (model router), `agents.home {}` (the reconcile, R90: which
  agents exist, their home workspace, active or not), and with the run token: `issues.get`, `issues.list`,
  `issues.add_agent_comment`, `artifacts.create`, `secrets.run_credentials` (code runs) and the R86 tools.
- context-svc `/rpc`: `context.issue(workspace_id, issue_id, agent_id)` (prompt layer 6 and the tool
  `context_issue`), and for the R90 knowledge tools `context.search(workspace_id, q, kinds?, limit, agent_id)` and
  `context.neighbors(workspace_id, label, id, limit, agent_id)`.
- OpenAI directly, with the workspace key: `POST {base_url}/responses` for `web_search` and the prompt improver.
- `codex app-server` in a container ([codex.md](codex.md)).
- OpenClaw Enterprise control plane OCC (`OCC_URL`, header `x-api-key`): Namespaces, Credential Sources,
  Configurations, Agents (one per active DoubleA agent, R90), deploys, and `POST /agents/{id}/chat` for chat,
  propose and plan runs (R88, [oce.md](oce.md)).
