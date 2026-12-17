# R90 design: every DoubleA agent is an OpenClaw Enterprise Agent

Status: design only. Nothing is built yet. Requirement: R90 (and R89) in
[../../inception/requirements.md](../../inception/requirements.md). It replaces R88 step 3's "one OCE Agent per
enabled model and effort" ([r88-step3-design.md](r88-step3-design.md)).

Three designs were compared ("simple", "oce-native", "resource"). This file is the "simple" one with the best
ideas of the other two. Rejected ideas are at the end, with the reason.

## Goal

- "+ New agent" in the frontend makes the agent in three places in one step: work-svc (a `users` row and a
  workspace member), the oce-svc registry (prompt, skills, harness) and OCE (an Agent of its own in the
  workspace's Namespace, visible in the OCE Console).
- All three or none. If OCE cannot take a new agent, the agent is not created anywhere.
- Edit updates all three. Disable takes the Agent out of OCE.
- Everything agentic is set in the frontend only. oce-svc carries it to OCE.
- Cedar still decides every tool call. The harness still sets the limits.
- It must work on this machine: at most 2 agent pods run at once.

## What the user sees

1. Organization settings → Agents → "+ New agent". The form has: name, key, description, instructions, harness,
   skills, teams, and new: **Model**, **Effort** ("Workspace default" is the first choice) and, for admins only,
   **May design new agents**.
2. Save. The agent row shows a badge "In OpenClaw: stopped". A link "Open in OpenClaw Console" opens the
   Console on this workspace's Namespace. The Agent is in the list under its key (for example `planner`), with
   "No current version" until its first chat.
3. Why the Console looked empty before: it opens on the Namespace `default`, which is empty. DoubleA's agents
   live in the Namespace `dw-<workspace id>`. The link carries `?namespace=<id>`, so the right one is selected.
4. First chat with a stopped agent: the chat shows "Starting Planner in OpenClaw Enterprise…", then the answer.
   Later messages answer at once while the agent stays running.
5. Edit the agent: the name, description, model and effort change in OCE. Prompt and skill edits need no OCE
   change (they travel with each chat, see Configuration).
6. Disable the agent: it disappears from the Console. Enabling it again (an admin saves it) makes a new Agent.
7. OCE is down or OpenAI is not set up: "+ New agent" answers with a clear error and creates nothing.
8. A third agent while two are running: the one unused longest is stopped first. If both are busy, the chat
   shows "Waiting for a free agent slot…" and fails after 5 minutes with "all agent slots are busy".

## Names and mapping

| DoubleA | OCE | Rule |
|---|---|---|
| Workspace | Namespace `dw-<32 hex of the workspace id>` | One per workspace. Also when the workspace uses the `.env` fallback key. The shared `dw-env` Namespace is no longer used. |
| OpenAI key of the workspace | Credential Source `openai` in that Namespace | As today. A workspace on the `.env` key gets that key in its own Source. |
| Agent | one Agent + one Configuration | Agent name = the agent **key**. |
| Agent name, description | `agents.entries.main.identity.name`, `.description` in its Configuration | Changed with a PATCH. |
| Agent model, effort | its Configuration | One model and one effort per agent. |

Why the key is the OCE name: OCE cannot rename an Agent (PATCH has no `name`). A rename would mean delete and
create, which loses the Agent's sessions and logs. The key never changes and is unique, so it is safe.

A workspace with zero agents keeps its Namespace and Credential Source and has no Agents.

The `dw-*` Namespaces belong to DoubleA. An Agent made by hand in one of them is deleted by the next sync.

## Configuration

What is stored in OCE for each agent (its Configuration):

- the chat endpoint switched on,
- provider `dw`: base URL and `${OCE_MODEL_API_KEY}` (never the key itself),
- one model and its effort (`thinkingDefault`),
- `agents.entries.main`: `identity.name` and `description` (description left out when empty, cut at 500),
- OpenClaw's own tools denied, `utilityModel ""`, `skipBootstrap true` (all as today).

What travels with each chat request (as today):

- the system message: base text, the agent's prompt version, its skills, the harness text, the Cedar rules text,
  the context pack,
- the tool list for this run (already filtered by Cedar),
- the conversation label.

What is never stored in OCE, and why:

- Prompt text: OCE has no system-prompt field for an agent.
- Skills as OCE skills: they need "dedicated" Agents. This installation only offers "embedded".
- Tool list: it depends on the Cedar rules of each run.
- Harness limits and teams: oce-svc and work-svc enforce them.

So an edit touches OCE only when name, description, model, effort or the base URL changed. A running Agent with
an old Configuration is redeployed in the background when no run is in flight (existing code).

## Chat path

1. Browser → work-svc (Cedar `agent.use`, rules, run token) → oce-svc `runs.start` → `execute`.
2. `execute` asks `models.route(..., runner="oce", agent=agent)`. That calls `occ_agents.acquire`, which returns
   this agent's own OCE Agent id (deploying it first when it is stopped).
3. oce-svc sends `POST /agents/{agentId}/chat` to OCC with the system message, the new messages, the tools and
   the label.
4. The model asks for a tool → oce-svc runs it: approval gate → harness `max_tool_calls` → work-svc or
   context-svc, where Cedar checks the call with the run token. The result goes back in the next request.
5. Model and effort are the agent's. What a chat asks for (`input.model`, `input.effort`) is not used for OCE
   runs. `run.started` reports it in `requested_model` / `requested_effort` when it differs.
6. The label is a hash of the session key **and the Agent's revision**. Every deploy is a new revision and OCE
   does not promise history across revisions. A new revision therefore starts a clean OCE session, and oce-svc
   sends the earlier turns once (existing history code).
7. Codex code runs do not touch OCE. Their model is `input.model`, else the agent's, else the harness's.
8. "Improve with AI" no longer needs an OCE Agent (a workspace may have none). It calls OpenAI directly with the
   workspace key, as `web_search` does.

## Slots and memory

- A created or stopped Agent costs nothing: no pod.
- A running Agent is one pod that requests 2560Mi. At most `OCE_MAX_RUNNING_AGENTS` = 2 run at once, counted
  over all workspaces.
- Agents are deployed only when a run needs them. Saving an agent or a key deploys nothing.
- No free slot: stop the running Agent unused longest that has no run in flight, then deploy.
- Both slots busy: retry every 2 s. Slot wait and deploy wait together are at most `OCE_DEPLOY_WAIT_S` (300 s).
  Then the run fails with "all agent slots are busy: try again".
- No fallback to another agent. A chat for agent A never runs on agent B's pod.
- Idle for `OCE_AGENT_IDLE_S` (1800 s): stopped. No agent is kept warm.
- A failed deploy is stopped at once. Today a failed deploy keeps its 2560Mi pod and no slot counts it.
- Every deploy runs OCE's startup model check. That is a real model call: it costs a little, and it fails
  while the OpenAI account has no credits.

## Create / edit / disable flow

Rule: work-svc's `users` row says whether an agent exists and is active. The registry says what OCE should hold.
The sync makes OCE match.

Create or edit (`PUT /api/v1/agentic/agents`, work-svc `_save`):

1. Cedar checks, reserved key, key clash (as today).
2. New key: insert the `users` row and the workspace member, flush.
3. Name, description, `is_active`, teams, flush. (Moved before the oce-svc call.)
4. `agents.upsert {agent, workspace_id, created_by}`. This is now the last step before the commit.
5. Commit.
6. If the commit fails for an agent that was not active before: best effort `agents.disable {key, workspace_id}`,
   then the error goes on.

Inside `agents.upsert` (oce-svc):

1. Check the fields. Unknown harness → -32004. Key owned by another workspace → -32009. Model not enabled →
   -32602. Agent not active before and OpenAI not set up → -32012. Nothing is written yet.
2. Write the registry row and the prompt version. Commit.
3. `occ_sync.sync_workspace(workspace)` (waits up to 10 s for the lock). For a new agent this is 4 OCC calls:
   GET Namespace, GET Agents, POST Configuration, POST Agent.
4. Agent **not active before** and OCE did not take it (down, busy, refused): put the registry back (a new row
   and its prompt version are deleted; a disabled row is disabled again) and answer -32013. work-svc rolls back
   and the browser gets 503 with oce-svc's own sentence ("<why>: the agent was not created").
5. Agent **already active** (an edit) and OCE did not take it: the edit stays. The answer says
   `oce.synced = false`. The reconcile loop finishes it. Chats are right meanwhile (the prompt travels with
   each chat).

Disable (`DELETE /api/v1/agentic/agents/{key}`):

1. work-svc: `is_active = False`, flush → `agents.disable {key, workspace_id}` → commit.
2. oce-svc: registry `status = disabled` and commit (new runs are refused from now). Then the sync: stop, DELETE
   Agent, DELETE Configuration, delete the row. A run in flight delays this until it ends (existing code).
3. OCE down: disable still succeeds. The reconcile loop removes the Agent later.

There is no hard delete. Issues, comments and runs point at the `users` row. "Remove" means disable.

What can still go wrong, and who repairs it:

| Case | Repair |
|---|---|
| work-svc crashes after `agents.upsert` and before its commit | Reconcile: the key is not in `agents.home` after 120 s → registry disabled → Agent removed. |
| Disable: work-svc's commit fails after the RPC | Reconcile: `agents.home` says active → registry active again → Agent made again. |
| oce-svc crashes between POST Configuration and POST Agent | The next sync finishes it or removes it (existing code). |
| Agent made in OCC but its row not saved | Adopted by name (existing `_create` 409 path). |
| The Agent is deleted in the Console, or OCC is rebuilt | The next sync makes it again (existing code). |

## Sync and reconcile

`sync_workspace(ws)` keeps its lock (`oce:occ:lock:<ws>`) and its shape. What changes:

- Wanted set = the active registry agents of this workspace (was: every enabled model and effort).
- Per agent: `model, effort = models.pick(conf, agent.model, agent.effort)`. A model the admin later switches
  off falls back to the workspace default.
- Rows are keyed by `agent_key`.
- No key or no enabled model → `_drop` as today: Agents, Configurations and the Source leave OCE. The reason:
  the key must leave OCE, and OCE refuses to delete a Source that an Agent still uses. The agents stay in
  DoubleA with the status "Set up OpenAI first" and come back when a key is saved.
- Orphan rule as today: an Agent in the Namespace that is not a wanted key and not one of our rows is removed.
- Background plan: only running Agents on old values or an old key are redeployed. Nothing is deployed eagerly.
- Saving the OpenAI settings (`models.sync`) runs the same sync, so every agent's Configuration follows a new
  base URL or default model.

`reconcile()` (every `OCE_RECONCILE_S`, after 5 s while something is down):

1. Ask work-svc `agents.home {}` once. No answer → change nothing, try again soon.
2. `align(homes)`: registry rows older than 120 s follow work-svc. Missing or inactive there → `disabled`.
   Active there but disabled here → `active`. A row without a workspace gets it. It only changes these two
   fields and never deletes.
3. A leftover `env` row in `oce.occ_namespaces`: drop what it holds, then delete the row.
4. `sync_workspace` for every workspace that has a Namespace row or an active registry agent.

## Migration

1. `make migrate` in oce-svc: the tables change (see Tables). The old variant rows are deleted.
2. Restart oce-svc and work-svc together (`agents.upsert` now needs `workspace_id`).
3. The first reconcile (5 s after start) finds the old Agents (`dw-gpt-6-luna-minimal` and any other
   `dw-<model>-<effort>`) as orphans: stop, DELETE Agent, DELETE Configuration. The failed pod that holds
   2560Mi today goes with it.
4. `dw-livecheck` and `default` are not ours and stay. A person can delete `dw-livecheck` in the Console.
5. Registry agents saved before this change have no workspace. Reconcile fills it from `agents.home`. Until
   then `runs.start` answers "save the agent again".
6. If OCC is down at that moment, the old Agents stay until it is back.

## Tables

One Alembic revision in oce-svc after `63f29630ca85`. No work-svc migration.

`oce.agents` (registry), new columns:

| Column | Type | Meaning |
|---|---|---|
| `workspace_id` | uuid, null, indexed | The agent's home workspace. |
| `model` | varchar(120), null | Null = workspace default. |
| `effort` | varchar(20), null | Null = the model's default effort. |

`oce.occ_agents`:

- `DELETE FROM oce.occ_agents` (the old variant rows).
- New column `agent_key text not null`.
- Drop `UNIQUE (ws_key, model, effort)`. Add `UNIQUE (ws_key, agent_key)`.
- `model` and `effort` stay. They now mean "what this Agent's Configuration holds".
- All other columns are unchanged.

`oce.occ_namespaces`: unchanged.

## Proposals

R32 works again without a built-in orchestrator:

- An admin ticks "May design new agents" on any agent. Only people with Cedar `agent.manage` may change it.
  A team owner's edit keeps the stored value.
- The flag is the existing registry column `can_propose_agents`. work-svc now passes it through.
- The tool `agents_propose` is offered when the agent has the flag and Cedar gives it `context_read`. Its text
  no longer says "orchestrator only".
- "Ask" in the frontend asks work-svc for the designer: the oldest active agent of the workspace with the flag
  that can chat. None → 409 "No agent may design agents yet: tick 'May design new agents' on an agent".
- The run is a normal chat on the designer's own OCE Agent. Accepting a proposal runs the normal create, so the
  new agent appears in the Console like any other. An accepted agent never gets the flag by itself.
- The key `orchestrator` stays reserved.

The flag is a registry field set under Cedar `agent.manage`. A Cedar action of its own (`agent.propose`) is a
later step.

## Tools and knowledge

- Unchanged: every DoubleA tool is a client function tool sent with the chat request. `available(rules)` filters
  by the run's Cedar rules. Each call is checked again by Cedar in work-svc or context-svc. OpenClaw's own tools
  stay denied.
- A tool server inside the pod (MCP) is not possible: the pod may not reach this machine's services.
- OCE has no knowledge or retrieval service of its own. The knowledge graph and RAG stay in context-svc.
- Today an agent reaches the graph only for one issue (`context_issue`). Two new tools, both behind Cedar
  `context_read`:
  - `knowledge_search {query, kinds?, limit ≤ 10}` → context-svc `context.search` (RAG).
  - `graph_neighbors {label, id, limit ≤ 50}` → context-svc `context.neighbors`.
- Both new RPCs take `agent_id` and call the same `guard` as `context.issue`. Results are cut at 12,000
  characters.
- Known limit: like `context_issue`, the Cedar check is on the workspace, not on each team. An agent on one
  team can find text of another team in the same workspace.
- Later: code-graph tools and agent memory.

## Status

`GET /api/v1/agentic/status` (work-svc → `system.status`) becomes the source for the frontend:

- OCE connected or not, the Console URL, the workspace's Namespace (id and name), slots (max, running).
- One item per active agent: key, name, model, effort, state, reason, revision, runs in flight, Console link.
- States: `absent` (not in OCE now), `stopped`, `deploying`, `running`, `failed`.

Frontend badges: "In OpenClaw: stopped", "Starting…", "Running", "Cannot start: <reason>", "Not in OpenClaw:
<reason>" (for example "Set up OpenAI first").

## Tests

All with the fakes. No test talks to the real OCC.

- `fake_store.py`: rows by `(ws_key, agent_key)`, plus a registry list. `fake_occ.py`: accepts
  `agents.entries.main`, refuses a second entry, still refuses `name` in PATCH, a failed deploy keeps a "pod"
  until stop.
- `test_occ_resources.py`: name = key; `agent_values` snapshot; no key in any body; the values pass the pinned
  schema file when the OCE checkout is present.
- `test_occ_sync.py`: create → one Configuration and one stopped Agent named the key, nothing deployed; edit
  name or model → PATCH and a background redeploy only if running; prompt-only edit → no OCC write; disable →
  Agent then Configuration gone, delayed with a run in flight; old `dw-*` Agents removed; zero agents keeps the
  Namespace and Source; no key → drop, then all agents back on `models.sync`; two workspaces → two Namespaces;
  `.env` key → the workspace's own Namespace; `align` (grace, both directions, work-svc down → no change).
- `test_occ_agents.py`: lazy deploy; third agent stops the one unused longest; never one with a run in flight;
  no fallback; wait for a slot then "busy"; a failed deploy is stopped and frees its slot; idle stop for every
  agent; status states.
- `test_registry.py`: upsert needs `workspace_id`; key of another workspace → -32009; new agent and OCC down →
  -32013 and no registry row; edit and OCC down → saved, `synced false`; missing flag, model, effort are kept;
  disable removes; enhance with zero agents makes no OCC call.
- `test_models.py`, `test_oce_runner.py`: `route(agent=...)`; the agent's model wins over the chat's and
  `requested_model` reports it; the label changes with the revision; `agent.deploying` payload.
- `test_tools.py`, new `test_context_tools.py`: the designer gate; the two new tools and their gate.
- work-svc: `_save` order; 503 creates nothing; the disable call after a failed commit; `agents.home`; the flag
  only for admins; the designer route; accept → upsert with the workspace.
- `test_non_agentic.py` in both services: no OCC call, routes hidden.
- Frontend (its session): typecheck after `npm run api:sync`, then localhost:5173, `NON_AGENTIC=TRUE` first.

## Not verified live

Can be checked now (no OpenAI credits needed):

- "+ New agent" → the Agent is in the Console under its key, in the workspace's Namespace.
- OCC accepts `agents.entries.main` with `identity.name` and `description` at save. The keys are in the pinned
  schema and OCC writes `identity.name` itself at deploy. If `description` is refused, drop it in
  `agent_values`.
- Edit raises the Configuration generation. Disable removes the Agent. The old `dw-<model>-<effort>` Agent is
  gone.
- A deploy attempt fails with the billing reason and leaves no pod (read-only `kubectl`).
- The Console answers on the `OCC_URL` origin under `/console/agents?namespace=<id>`. The path and the
  parameter are from the Console source; the origin was not opened.

Cannot be checked until the OpenAI account has credits:

- A successful deploy and how long it takes (docs: about 24–30 s to ready).
- A chat turn, client tools and the per-request system message on the real OCE.
- Whether OCE keeps a session across a stop and deploy (the design does not depend on it).
- How long a stop takes, and whether a stop plus a new deploy fit in memory next to the Compose services.
- The prompt improver against the real OpenAI API.

## Frozen interfaces

Settings (oce-svc `app/config.py`, `.env.example`):

```
OCE_MAX_RUNNING_AGENTS=2   # unchanged
OCE_AGENT_IDLE_S=1800      # new name of OCE_VARIANT_IDLE_S (the old name is still read)
OCE_DEPLOY_WAIT_S=300      # now: slot wait + deploy wait together
OCE_DEPLOY_TIMEOUT_S=900   # unchanged
OCE_RECONCILE_S=600        # unchanged
OCE_CONSOLE_URL=           # new; empty = OCC_URL
```

Constants: `occ_sync.GRACE_S = 120`, `occ_agents.SLOT_POLL_S = 2.0`.

Redis keys: no new key. Unchanged: `oce:occ:busy:<agent_id>`, `oce:occ:seen:<agent_id>:<label>`,
`oce:occ:lock:<ws>`, `oce:occ:dirty:<ws>`, `oce:occ:lock:slots`, `oce:settings-gen:<ws>`. `<ws>` is always a
workspace uuid now (never `env`).

`utils/occ_resources.py`:

```python
def ws_key(workspace_id: str) -> str                 # normalized uuid; None or "env" raises ValueError
def namespace_name(key: str) -> str                  # "dw-<32 hex>"
def ws_of_namespace(name: str) -> str | None         # "dw-env" is no longer ours
def agent_name(key: str) -> str                      # the agent key
def agent_values(*, name: str, description: str, model: str, effort: str | None,
                 base_url: str | None) -> dict
# = today's variant_values(model, effort, base_url) plus
#   values["agents"]["entries"] = {"main": {"identity": {"name": name}, "description": description[:500]}}
#   ("description" left out when empty)
def reason(error: dict | None, name: str, model: str) -> str
# key_fp, conf_fp, deploy_fp, error_of: unchanged. Removed: ENV, variant_values.
```

`utils/occ_store.py` (rows are plain dicts; `AGENT_FIELDS` gains `agent_key`):

```python
async def list_agents(ws_key: str | None = None) -> list[dict]        # ordered by ws_key, agent_key
async def get_agent(ws_key: str, agent_key: str) -> dict | None
async def save_agent(ws_key: str, agent_key: str, **fields) -> dict   # new row needs configuration_id, conf_fp, model, effort
async def find_agent(agent_id: str) -> dict | None                    # unchanged
async def touch(agent_id: str) -> None                                # unchanged
async def delete_agent(row_id) -> None                                # unchanged
async def delete_ns(ws_key: str) -> None                              # new
# registry reads and writes used by the sync:
async def registry_agents(ws_key: str) -> list[dict]   # active, this workspace: {key, name, description, model, effort}
async def registry_rows() -> list[dict]                # all: {key, workspace_id, status, updated_at}
async def set_registry(key: str, *, status: str | None = None, workspace_id: str | None = None) -> None
async def agent_workspaces() -> list[str]              # workspaces that have an active registry agent
```

`utils/occ_sync.py`:

```python
async def sync_workspace(ws_key: str, conf: dict | None = None, *, wait_s: float = WAIT_S) -> dict
# → {"namespace": ns_id | None, "changed": bool,
#    "agents": [{"key", "model", "effort", "agent_id", "state"}], "deploying": [key, ...],
#    "error"?: str, "down"?: True, "busy"?: True}
async def drop(ws_key: str) -> dict                    # unchanged
async def align(homes: list[dict]) -> int              # registry rows changed
async def reconcile() -> bool                          # True = something was down
# Removed: variants(), _variant(). New inside: _agent(c, ws_key, ns_id, cs_id, spec, base_url, row, listing),
# _plan(rows, kfp) -> list[str].
```

`utils/occ_agents.py`:

```python
async def acquire(ws_key: str, conf: dict, agent: dict, lease: str,
                  on_deploy: Callable | None = None) -> tuple[str, str, str | None, str | None]
# → (agent_id, model, effort, revision_id). `agent` = the registry row as a dict.
# model, effort = models.pick(conf, agent["model"], agent["effort"]). An agent not in OCE yet is synced first.
# on_deploy(model: str, effort: str | None, reason: str); reason is "starting" or "waiting"; each at most once.
def schedule(ws_key: str, keys: Iterable[str] = (), wait_for: Iterable[str] = ()) -> None
async def release(agent_id: str, lease: str) -> None   # unchanged
async def in_flight(agent_id: str) -> int               # unchanged
async def status(ws_key: str) -> list[dict]
# one item per active registry agent of the workspace:
# {"key", "name", "model", "effort", "agent_id", "namespace_id", "state", "reason", "revision", "error",
#  "in_flight", "last_used_at"};  state: absent | stopped | deploying | running | failed
async def slots() -> dict                               # {"max", "running"}, unchanged
async def stop_idle() -> list[dict]                     # every agent the same; no default kept
# Removed: _fallback, _is_default. A deploy that ends "failed" is followed by POST .../stop.
```

`utils/models.py`:

```python
@dataclass
class Route:   # new fields
    agent_key: str | None = None
    revision: str | None = None     # the Agent's active revision (runner oce)

async def route(workspace_id: str | None, model: str | None, effort: str | None, *,
                runner: str | None = None, lease: str | None = None,
                on_deploy: Callable | None = None, agent: dict | None = None) -> Route
# runner "oce": `agent` and `workspace_id` are required. The model and effort come from the agent.
# `model` / `effort` are only what the run asked; they land in requested / requested_effort when different.
# Without a runner: unchanged.
```

`runners/oce.py`: `def label(session_key: str, revision: str | None = None) -> str` (no revision = today's
value). `complete()` is removed.

New `utils/openai_text.py`:

```python
async def respond(route: Route, instructions: str, text: str, timeout_s: int = 120) -> str
# POST {route.base_url}/responses with the workspace key. Failures → RpcError -32013, text redacted.
```

oce-svc RPC:

```
agents.upsert {agent, workspace_id, created_by?}
  agent: {key, name, description?, instructions?, profile?, harness_key?, skills?,
          model?, effort?, can_propose_agents?}
  A field missing from `agent` keeps the stored value (model, effort, can_propose_agents).
  model: null = workspace default.
  → the agent row + prompt + "oce": {"state", "synced": bool, "agent_id", "namespace_id", "reason"}
  errors: -32602 bad field or model not enabled · -32004 unknown harness · -32009 key of another workspace
          -32012 OpenAI not set up (agent not active before) · -32013 OCE not reachable or busy (same)
agents.disable {key, workspace_id} → the agent row + "oce": {"removed": bool, "reason"}
agents.list {workspace_id?}         → rows (now with workspace_id, model, effort)
agents.get {key}                    → as today, plus workspace_id, model, effort
agents.enhance_prompt               → same params and result; no OCE Agent used
runs.start                          → refuses -32009 when the agent's workspace is not the run's,
                                      or the agent has no workspace yet ("save the agent again")
models.sync {workspace_id}          → the sync result above (key "agents", was "models")
system.status {workspace_id} →
  {"oce": {"connected", "occ_url", "health", "installation_id"?, "console_url",
           "namespace": {"id", "name"} | null},
   "slots": {"max", "running"}, "models": [...],
   "agents": [status items + "console_url"],
   "sandbox_image", "openai_key_fallback", "workers"}
```

Console links: `<console>/console/agents?namespace=<namespace id>` and
`<console>/console/agents/<agent id>?namespace=<namespace id>`.

Run events: `agent.deploying {agent_key, name, model, effort, reason}`. `run.started` gains `agent_key` and
`revision` and keeps `model`, `effort`, `requested_model`, `requested_effort`, `agent_id`.

work-svc:

```
RPC  agents.home {workspace_id?} → [{"key", "workspace_id", "user_id", "is_active"}]
     (agents whose home is that workspace; no workspace = every workspace; committed rows only)
PUT  /api/v1/agentic/agents            body + model: str|null, effort: str|null, can_propose_agents: bool|null
     answer + "oce": {"state", "synced", "reason"} | null
     400 OpenAI not set up · 409 key taken · 503 OCE not reachable (nothing saved)
     can_propose_agents not null from a caller without agent.manage → 403
GET  /api/v1/agentic/agents/{key}      + model, effort, can_propose_agents
GET  /api/v1/agentic/agent-proposals/designer → {"agent_key"} or 409
GET  /api/v1/agentic/status            → system.status as above
OCE_FIELDS = key, name, description, instructions, profile, harness_key, skills, model, effort
             (+ can_propose_agents only when an admin sent a value)
agent_pick.Purpose gains "design"
```

Tools (oce-svc `features/context_tools.py`, same tuple shape as `platform_tools.SPECS`) and context-svc RPC:

```
knowledge_search {query, kinds?, limit}  gate ("tool", "context_read")
graph_neighbors {label, id, limit}       gate ("tool", "context_read")
agents_propose                           gate ("designer", "")  (was ("orchestrator", ""))
context.search    {workspace_id, q, kinds?, limit=10, agent_id?} → as search.query
context.neighbors {workspace_id, label, id, limit=50, agent_id?} → as graph.neighbors
```

## Build parts

Parts A–D can be built at the same time against the interfaces above. Their file lists do not overlap. Ship
order: migration, then oce-svc and work-svc together, then the frontend.

**A. oce-svc: OCE resources, sync, slots**
- Files: `app/models/occ.py`, `app/models/registry.py`, one new file in `migrations/versions/`, `app/config.py`,
  `app/utils/occ_resources.py`, `app/utils/occ_store.py`, `app/utils/occ_sync.py`, `app/utils/occ_agents.py`,
  `app/utils/redis.py` (docstring), `tests/fake_store.py`, `tests/fake_occ.py`, `tests/test_occ_resources.py`,
  `tests/test_occ_sync.py`, `tests/test_occ_agents.py`.
- Work: the migration; re-key from (model, effort) to agent key; `agent_values`; wanted set from the registry;
  `align` and the new `reconcile`; no `env`; no fallback; wait for a slot; stop a failed deploy; `status`.

**B. oce-svc: registry and run path**
- Files: `app/features/registry.py`, `app/features/model_sync.py`, `app/features/execute.py`,
  `app/features/runs.py`, `app/utils/models.py`, `app/runners/oce.py`, new `app/utils/openai_text.py`,
  `tests/test_registry.py`, `tests/test_models.py`, `tests/test_oce_runner.py`, `tests/test_non_agentic.py`,
  new `tests/test_openai_text.py`.
- Work: `agents.upsert` / `agents.disable` with the workspace and the OCE step (all or none for a new agent);
  `agents.list` filter; `route(agent=...)`; the label with the revision; new events; the improver on OpenAI
  directly; `system.status`.

**C. work-svc**
- Files: `app/features/agents.py`, `app/features/agent_pick.py`, `app/features/agent_rpc.py`,
  `app/schemas/inbox.py`, new `tests/test_agents_oce.py`, `tests/test_agent_pick.py`,
  `tests/test_orchestrator.py`, `tests/test_agentic_status.py`.
- Work: `_save` order (oce-svc call last); `workspace_id` on upsert and disable; the disable call after a
  failed commit; new fields; the flag only for admins; `agents.home`; the designer route. Another session is
  editing `agents.py` now: do this after it.

**D. Tools and knowledge**
- Files: oce-svc `app/features/tools.py`, new `app/features/context_tools.py`, `tests/test_tools.py`, new
  `tests/test_context_tools.py`; context-svc `app/features/agent.py`, new `tests/test_agent_search.py`.
- Work: the two new tools; `context.search` and `context.neighbors` with `guard`; the designer gate and tool
  text. The context-svc file belongs to the context-svc session: agree with it first.

**E. Docs (same change as the code)**
- Files: `services/oce-svc/docs/oce.md`, `data.md`, `api.md`; `specs/oce-svc.md`, `specs/agent-runs.md`,
  `specs/work-svc-api.md`, `specs/context-svc.md`; `.env.example`; `aidlc-docs/inception/requirements.md`
  (R82: the model belongs to the agent on OCE; R88: the improver calls OpenAI directly); new
  `aidlc-docs/construction/plans/r90-agents-in-oce.md` (checkboxes); `aidlc-docs/aidlc-state.md`;
  `aidlc-docs/audit.md`.

**Frontend (owned by the frontend session; listed here, not planned as edits)**
- Agent form: Model and Effort selects ("Workspace default" first); admin-only checkbox "May design new
  agents".
- "+ New agent" is disabled with a hint while OpenAI is not set up. A 503 on save shows oce-svc's own sentence
  ("<why>: the agent was not created"). `oce.synced = false` shows "Saved. OpenClaw Enterprise will be
  updated when it is back".
- Agents list: a badge per agent from `GET /agentic/status` (poll while anything is starting) and a header line
  "OpenClaw Enterprise: connected · 1 of 2 running · Open Console" using `console_url`.
- Chat: the model picker is read-only and shows the agent's model and effort; the lines "Starting <name> in
  OpenClaw Enterprise…" and "Waiting for a free agent slot…" from `agent.deploying`.
- "Ask" uses `GET /agentic/agent-proposals/designer` and shows its 409 text.
- `npm run api:sync`; all of it inside the agentic gate; check localhost:5173 with `NON_AGENTIC=TRUE` first.

## Open questions for the user

1. **The model moves from the chat to the agent.** OCE fixes model and effort per Agent, so the chat's model
   picker becomes read-only (this changes R82). Recommended: yes.
2. **The Console lists the agent by its key** (`planner`), with the display name inside the Agent. The other
   choice, "Planner (planner)", loses the Agent's sessions on every rename. Recommended: the key.
3. **"+ New agent" fails while OCE is down or OpenAI is not set up**, so nothing is ever half-made. The other
   choice saves the agent and shows "not in OpenClaw yet". Recommended: fail clearly.

## Rejected ideas

- Prompt and skills in the Agent's workspace files (`AGENTS.md`): file injection is not proven here (the two
  readers disagree about `skipBootstrap`), files can only be changed while the Agent runs, and a wrong guess
  makes an agent answer without its role. Can come back later as a read-only copy for the Console.
- Switching an Agent's model per chat (PATCH + redeploy): about a minute of downtime and a paid check per
  switch, and two chats would fight over one Agent.
- Deploy on create, or when a chat is opened: every deploy is a paid model call.
- A Cedar action `agent.propose` now: larger change; the flag under `agent.manage` is enough for this step.
- Overwriting the Credential Source with a dummy key when the key is removed: a fake secret that looks valid.
- Hard delete of agents: runs and comments point at the `users` row.
