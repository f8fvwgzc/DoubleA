# OpenClaw Enterprise (R88, R90)

Chat, propose and plan runs (runner `oce`) run on OpenClaw Enterprise (OCE). oce-svc talks only to its control
plane OCC (HTTP, `OCC_URL`, header `x-api-key: OCC_API_KEY`). Codex code runs are unchanged: own sandbox container,
tools over `/mcp` ([codex.md](codex.md)).

> **Another project, or Kubernetes?** [OCE-API.md](OCE-API.md) (R91). A namespace made through `/v1` is synced by the
> same code as a workspace: wherever this page says workspace, read namespace.

**Every active DoubleA agent is one Agent in OCE (R90).** It has its own Configuration, lives in its workspace's
Namespace and is named by the agent key. It is made when the agent is saved, deployed when a run first needs it, and
removed when the agent is disabled. R88 step 3 kept one Agent per enabled model and effort, shared by all agents;
that is gone. Plans: [r90-agents-in-oce.md](../../../aidlc-docs/construction/plans/r90-agents-in-oce.md) (what was
built), [r90-agents-in-oce-design.md](../../../aidlc-docs/construction/plans/r90-agents-in-oce-design.md) (design),
[r88-openclaw-enterprise.md](../../../aidlc-docs/construction/plans/r88-openclaw-enterprise.md). Why OCE:
[openclaw-enterprise-evaluation.md](../../../aidlc-docs/construction/plans/openclaw-enterprise-evaluation.md).

**Not yet checked live.** R88 tried Namespaces, keys, Configurations, Agents and deploys against a real local OCC
(2026-12-17). The deploy stopped at OCE's startup model check because the workspace's OpenAI account had no credits,
so no chat turn has run on that OCC. R91 ran one on 2026-12-20: OCE's published `latest` images on a new k3d
cluster, through `/v1`, with a fake OpenAI endpoint. The real OpenAI API is still untried. R90 was checked against the real OCC through the app (2026-12-17, list in
[the R90 plan](../../../aidlc-docs/construction/plans/r90-agents-in-oce.md)): the migration and the first reconcile,
create / edit / disable of an agent, `agents.entries.main.description` at save, a `${...}` text in a description
stored escaped, and a failed deploy that leaves no pod. Still unverified: the Console page itself (it needs the
admin sign-in), the revisions list used after a restart, the Namespace name `dw-<hex>-2`, the chat SSE and
tool-call shapes, tool-name clashes beyond `web_search`, deploy and outage times, and the prompt
improver against the real OpenAI API.

## Names
| DoubleA | OCE | Rule |
|---|---|---|
| Workspace | Namespace `dw-<32 hex of the workspace id>` | One per workspace, also when it runs on the `.env` key. Kept for good. OCC keeps the name of a deleted Namespace reserved, so one that was deleted in the Console is made again as `dw-<hex>-2` (up to `-9`) |
| The workspace's OpenAI key | Credential Source `openai` (static) in that Namespace | A workspace without its own key gets the `.env` fallback key in its own Source |
| Agent | one Configuration + one Agent (embedded) | The Agent's name is the agent **key**: OCC cannot rename an Agent, and the key never changes |
| Agent name, description | `agents.entries.main.identity.name`, `.description` in its Configuration | The description is left out when empty and cut at 500 characters. A `${NAME}` or `${NAME:-x}` in either text is stored as `$${NAME}`: OpenClaw would else replace it with an environment variable of the pod (the model key is one), or fail to start when the variable is not set. It still reads `${NAME}` in OCE |
| Agent model, effort | its Configuration | One model and one effort per agent |

`ws_key` in the code and tables is the workspace uuid. R88's shared Namespace `dw-env` is no longer used: the
reconcile removes what it holds and forgets its row (the empty Namespace stays in OCE). The `dw-*` Namespaces belong
to DoubleA: an Agent made by hand in one of them is removed by the next sync.

## Runner `oce`
- Chat, propose and plan runs use runner `oce` (was `openclaw`). The oce-svc Alembic data migration `c4e1a7b90d52`
  renamed `harness_profiles.runner` and the runner of unfinished runs; finished runs keep `openclaw` (they ran
  there). The harness allows `oce` or `codex`; the seeds `chat-safe` and `plan-safe` use `oce`.
- `runners/oce.py` sends each run to its agent's own Agent (below): `POST {OCC_URL}/agents/{agent_id}/chat`, native
  Chat Completions SSE. No `model` field and no `x-openclaw-*` headers: OCC fixes the model and effort per Agent.
- **Model and effort belong to the agent**, not to the chat. What a run asks for (`input.model`, `input.effort`) is
  only reported: `run.started` shows it as `requested_model` / `requested_effort` when it differs. A run never moves
  to another agent's Agent.
- Request: prompt layers 1–6 as the system message, layer 7 as the user message, the run's tools as client function
  tools (`ToolSpec.chat()`), `tool_choice: auto`. DoubleA tools whose name clashes with an OpenClaw tool go out
  under another name (`web_search` → `doublea_web_search`) and come back under ours, also in the prompt's tool list.
- What is stored in OCE per agent: the chat endpoint, provider `dw` (base URL and `${OCE_MODEL_API_KEY}`, never the
  key), one model and its effort, name and description, OpenClaw's own tools denied. What travels with each request:
  the prompt, the skills, the harness and Cedar texts, the context pack and the tool list. So a prompt or skill edit
  needs no change in OCE.
- Tools: on `finish_reason: tool_calls` oce-svc runs every call itself (approval gate, then the tool bridge and
  Cedar in work-svc, [runs.md](runs.md#tools)) and sends a new request with the assistant tool calls and the
  `role: tool` results; system and tools are sent again each time (they apply per request). An approval wait holds
  no request open. Past the harness `max_tool_calls` the calls get a limit error and the model gets one more answer;
  if that answer asks for tools again the run fails with "tool call limit reached (N)". A call the person declined
  counts too, and once the limit is used up nobody is asked to approve a call ([runs.md](runs.md#tools)).
- Live control (R55): a pause closes an open approval, and its call goes through its gate again after resume (R92).
  Stop and pause cancel the open request and hold the tool calls that have not started; the
  native turn may still run to its end in OCE, but our tools are client-side, so nothing runs half-way. Resume sends
  the queued messages or "Continue where you stopped.". A message sent mid-answer waits for the next turn (no
  steering over HTTP). Two answers of one run are joined with a blank line.
- A chat answer 404 or 503 (the Agent was deleted or stopped outside DoubleA) fails the run with a readable text
  and asks for a sync of the workspace, so the next run finds the Agent made again or deploys it.
- One model turn may take at most 600 s (OCC's deadline), even if the harness `timeout_s` is longer. Per-request
  `max_output_tokens`, reasoning and parallel tool calls are not sent.
- The prompt improver (`agents.enhance_prompt`) does **not** use OCE: it is one direct OpenAI call with the
  workspace key (`utils/openai_text.py`, `POST {base_url}/responses`, like `web_search`). It works in a workspace
  with no agents and is capped at 100 s.

<a id="history"></a>
### Conversation history (`OCE_CHAT_HISTORY`)
- `label` (default): one OCC session per conversation, **person** and **Agent revision**. The session key is
  `ws:<workspace>:agent:<key>:by:<person>:<conversation or run id>`; the `user` label is `dw1-` + the first 60 hex
  of sha256(session key + revision), 64 bytes. Every deploy is a new revision, and OCC does not promise a session
  across revisions, so a redeployed Agent starts a clean session.
- Redis `oce:occ:seen:<agent_id>:<label>` holds a time mark (30 days): when the last run this session holds was
  made. No mark → the conversation's last 20 succeeded runs go first as user/assistant text. A mark → only the runs
  made after it (they ran on another revision). The mark moves once OCC sent anything in this run, also when the
  answer was then cut (stop, pause, error, timeout), and it never moves back. A run that got nothing from OCC
  leaves it, so the next run sends the same history again.
- Two runs of one conversation at once: the first request to a session without a mark is one at a time (the lock
  `oce:occ:seenlock:<agent_id>:<label>`, held until that request ends). The second run waits up to 20 s, then
  reads the mark again, so the history goes once. Still locked after 20 s → it goes on (the history may go twice).
- **Only the same person's runs count.** History is filtered by the run's starter (`trigger.by`), and the person is
  part of the session key. A conversation string that another member sends never reaches someone else's chat.
  work-svc also stores a `conversation` sent to `POST /runs` as `<caller id>:api:<value>`.
- `replay`: no label; every request carries the conversation's earlier runs and the whole run transcript. The
  fallback if the live check shows OCC does not keep tool turns in the session.

<a id="models"></a>
## Models
- The model router (`app/utils/models.py`): `workspace_conf` (60 s cache per process), `require_key`, `pick`,
  `route(workspace_id, model, effort, *, runner, lease, on_deploy, agent)` → `Route(model, effort, api_key, base_url,
  requested, agent_id, requested_effort, lease, ws_key, agent_key, revision)`. Only the models the workspace admin
  enabled in Organization settings (R59). `.env` `OPENAI_API_KEY` is the dev fallback.
- `runner="oce"` needs `agent` (the registry row) and the workspace. The model and effort are the agent's own, else
  the workspace default (`pick`: a model the admin later switched off falls back to the default model).
  `occ_agents.acquire` leases the agent's Agent; `models.release(route)` ends the lease when the run ends.
- Codex runs and `web_search` never touch OCC. A Codex run's model is the run's, else the agent's, else the
  harness's.
- The settings generation lives in Redis `oce:settings-gen:<ws>`, shared by every oce-svc process.

<a id="agents"></a>
## Create, edit, disable
Rule: work-svc's `users` row says whether an agent exists and is active. The registry (`oce.agents`) says what OCE
should hold. The sync makes OCE match.

**Create or edit** (`agents.upsert {agent, workspace_id, created_by?, new?}`, called by work-svc as the last step
before its commit; `new: true` when work-svc has just made the agent's `users` row):
1. Checks, nothing written yet: unknown harness → `-32004`; the key belongs to another workspace → `-32009`; a
   model or effort that is not enabled → `-32602` (checked for a new agent or a changed choice); an agent that was
   not active before and OpenAI is not set up → `-32012`.
2. The registry row and the prompt version are written and committed.
3. `sync_workspace` runs now (oce-svc waits up to 90 s for it). A new agent is four OCC calls: GET Namespace, GET
   Agents, POST Configuration, POST Agent. The Agent is **stopped**: saving deploys nothing.
4. The agent was **not active before** (new, or disabled until now) and OCE did not take it (down, busy, refused):
   the registry is put back (a new row and its prompt version are deleted; a disabled row gets its old values) and
   the answer is `-32013` "<why>: the agent was not created" ("was not enabled again" for a disabled agent).
   work-svc shows that sentence as its 503 and rolls back, so the agent exists in all three places or in none.
   `<why>` is the whole sync's error, or what OCC said for this one agent (the sync's `errors`): one agent that
   OCC refuses does not stop the sync of the others.
5. The agent was **already active** (an edit) and OCE did not take it: the edit stays saved and the answer says
   `oce.synced = false` with a reason. The reconcile loop finishes it. Chats are right meanwhile: the prompt travels
   with each request.

A field that is not sent keeps the stored value (`model`, `effort`, `can_propose_agents`); `model: null` means the
workspace default. An edit touches OCE only when the name, description, model, effort or base URL changed.

A create that fails in work-svc after step 3 leaves a registry row that no agent has (disabled, or still active
until the reconcile). With `new: true` nothing of such a leftover is kept: fields that are not sent get their
defaults (no flag, the default model and effort), and a leftover of another workspace that is not active moves to
the caller (its old prompt versions are deleted). An **active** row of another workspace is always `-32009`.

**Disable** (`agents.disable {key, workspace_id}`): the registry row turns `disabled` and is committed, so new runs
are refused at once. Then the sync stops the Agent, deletes it, deletes its Configuration and the row. A run in
flight delays this until it ends. OCE down: the disable still holds, and the reconcile removes the Agent later. The
answer says `oce: {removed, reason}`. There is no hard delete: enabling the agent again makes a new Agent.

| What went wrong | Who repairs it |
|---|---|
| work-svc fails after `agents.upsert` and before its commit | work-svc calls `agents.disable` (best effort). Else the reconcile: the key is not active in `agents.home` after 120 s → registry `disabled` → Agent removed |
| Disable: work-svc's commit fails after the RPC | Reconcile: `agents.home` says active → registry `active` again → Agent made again |
| oce-svc stops between POST Configuration and POST Agent | The next sync finishes it (a POST that finds its target already there adopts it) |
| The Agent is deleted in the Console, or OCC is rebuilt | The next sync makes it again |
| The Namespace is deleted in the Console | The next sync makes `dw-<hex>-2` and everything in it |

<a id="sync"></a>
## The sync (`utils/occ_sync.py`, `occ_ops.py`)
`sync_workspace(ws)` makes OCC match the workspace's active agents and OpenAI settings. It runs after
`agents.upsert`, `agents.disable`, `models.sync` (work-svc calls that after an OpenAI settings change) and in the
reconcile loop. It answers `{namespace, changed, agents: [{key, model, effort, agent_id, state}], deploying: [key],
errors: {key: why}}` and never raises for OCC or work-svc being down: the answer then has `error` (and `down` or
`busy`). One agent that OCC refuses does not stop the others: it is left out of `agents` and `errors` says why
(for example its old Agent is still being removed: "… try again in a minute").
- **Namespace** and **Credential Source**: made when missing. The key lives only in OCC (its PostgreSQL, the
  deploy's Kubernetes Secret, the Agent's env), never in oce-svc tables, logs or events. A new key → PATCH the
  Source, and the running Agents are redeployed in the background.
- **Per active agent**: a Configuration with today's values and an Agent named by the key, bound to the Source.
  Changed values → PATCH the Configuration. The Configuration uses the custom provider `dw` with the workspace base
  URL and `apiKey: "${OCE_MODEL_API_KEY}"` (OCC fills it from the Source at deploy; never a literal key), fixes the
  model and effort (`thinkingDefault`; effort `none` → `off`), sets `utilityModel ""` and `skipBootstrap`, and turns
  OpenClaw's own tools off (`tools.profile minimal`, a deny list, `exec.security deny`).
- **Removed**: a disabled agent, and any Agent in the Namespace that is not a wanted key and not one of our rows
  (also the old `dw-<model>-<effort>` Agents) → stop, delete the Agent, then its Configuration.
- **No key, or no enabled model** → the Agents, Configurations and Source leave OCE; the Namespace stays. The reason:
  the key must leave OCE, and OCE refuses to delete a Source that an Agent still uses. The agents stay in DoubleA
  with the status "Set up OpenAI first" and come back when a key is saved. A workspace with a key and no agent keeps
  its Namespace and Source.
- **Nothing is deployed here.** A stopped Agent stays stopped. Only running Agents on old values or an old key are
  redeployed, in a background queue (debounced 5 s per workspace); a redeploy waits up to 120 s for runs in flight.
- What exists is in `oce.occ_namespaces` / `oce.occ_agents` ([data.md](data.md)). Writes run under the Redis lock
  `oce:occ:lock:<ws>`. The lock has an owner token, is renewed while the sync works and is released only by its
  owner; a sync that lost its lock stops before the next write. The settings generation is checked before each
  write batch (moved → read again).

<a id="reconcile"></a>
### Reconcile and idle loops
Both run only with `OCC_URL` + `OCC_API_KEY` set and `NON_AGENTIC` off.
- `reconcile_loop`: 5 s after start, then every `OCE_RECONCILE_S` (5, 10, 20 … s while OCC or work-svc is down):
  1. Ask work-svc `agents.home {}` once: `[{key, workspace_id, user_id, is_active}]`. No answer → nothing changes.
  2. `align`: registry rows older than 120 s follow work-svc. Missing or inactive there → `disabled`. Active there
     but disabled here → `active`. A row without a workspace gets it. Only these two fields change; nothing is
     deleted. The reserved key `orchestrator` is never in `agents.home`, so an old row of it is disabled.
  3. Remove what the old `dw-env` Namespace holds.
  4. `sync_workspace` for every workspace that has a Namespace row or an active agent. One workspace whose settings
     cannot be read does not stop the others. A `dw-*` Namespace this database does not know is never touched.
- `idle_loop`: every 60 s, stop Agents not needed for `OCE_AGENT_IDLE_S` (no run and no deploy since then), never
  one with a run in flight. Every agent the same: none is kept warm.
- At start `occ_deploy.resume()` follows every deploy a row still says is under way (below).

<a id="slots"></a>
## Agents at run time (`utils/occ_agents.py`, `occ_deploy.py`, `occ_slots.py`, `occ_locks.py`)
A created or stopped Agent costs nothing: no pod. A running Agent is one Gateway pod (requests 2560Mi), so at most
`OCE_MAX_RUNNING_AGENTS` run at once, over every workspace (a "slot" each; 2 fits a 12 GiB Docker VM, use 1 at
7.65 GiB). For a run, `acquire(ws, conf, agent, lease, on_deploy)`:
1. OCE does not have the agent yet, or has it on old values → sync the workspace first.
2. Its Agent is running → use it. Running on old values or an old key (a model, effort or key change that was
   not deployed yet) and no other run on it → deploy it again first, so the run gets the model it is told.
3. A free slot → deploy it and wait.
4. No free slot → stop the running Agent unused longest that has no run in flight, then deploy.
5. Every slot busy → look again every 2 s. Whose turn it is (`occ_slots.py`): the next slot goes to the workspace that has
   the fewest, then to the run that has waited longest. When a run has waited 30 s, one running Agent takes no new runs
   until it is empty, and is then stopped for it: the one deployed longest ago in the workspace with the most slots. Runs
   in flight are never cut. The tickets are the Redis zset `oce:occ:busy:waiting` (90 s, renewed like run leases).

Slot wait and deploy wait together last `OCE_DEPLOY_WAIT_S` at most. Then the run is refused: "all agent slots are
busy: try again", or "the agent is still starting in OpenClaw Enterprise: try again in a minute" (the deploy goes on
in the background). These reasons, and OCE being away, are `occ_agents.NOT_NOW`: the run ends with
`result.refused`, and a task or a schedule tries again later without counting a failure. While it waits the run emits
`agent.deploying` with `reason` `starting` or `waiting`, each at most once. A Stop during the wait ends the run.

- **Deploys.** `POST …/deploy {"development": true}`, then the deployment is polled every 2 s, at most
  `OCE_DEPLOY_TIMEOUT_S`. Every deploy runs OCE's startup model check: a real model call, which fails while the
  OpenAI account has no credits.
- **A failed deploy is stopped at once**, so its pod holds no memory that no slot counts. It is retried at most
  once a minute, counted from the failure; in between, runs fail with its reason (not when OCE was away: that is tried
  again at once). A retry on the same key and values
  takes a free slot only: it never stops a working Agent. When that stop did not reach OCC the row keeps its slot,
  and the idle loop (every 60 s) and the next sync send the stop again.
- **Not every `failed` deployment failed.** OCC also says `failed` for one that a newer deploy replaced
  (`REVISION_SUPERSEDED`: oce-svc follows the newer one) and for one ended by a stop (`REVISION_STOPPED`: the row
  says `stopped`). Neither is stored as a failure, and no stop is sent.
- **A stop that OCC refused does not free the slot.** Only a stop OCC took (or 404 / 409: already stopped or gone)
  counts; on any other answer the row keeps its state.
- **After a restart** a row may still say `deploying` with nobody following it. oce-svc finds the revision OCC made
  for it (`GET …/agents/{id}/revisions`) and follows it to the end; no new revision after 10 s → the row takes what
  OCC says, unless someone marked the row again meanwhile. While OCC does not answer, oce-svc asks again every 2 s.
  An Agent that was deleted during its deploy (404) is stored `stopped` and holds no slot.
- **Slot changes are one at a time**, over every oce-svc process (the lock `oce:occ:lock:slots`): a deploy, a
  background redeploy and a stop each read the row and the key fingerprint again under the lock, so a deploy is
  marked with the values OCC really deploys. A stop that is cancelled half-way puts the row's state back.
- **Runs in flight** are the Redis zset `oce:occ:busy:<agent_id>` (lease → expiry). A lease lives 90 s and is
  renewed every 30 s by the process that runs the run, so the leases of a process that died are gone after 90 s
  (a lease that Redis lost under a live run is written again at the next renewal). A
  stop, an idle stop or a redeploy never starts while an Agent has one. At shutdown the scheduler waits for its
  workers (20 s at most), then the process drops its leases.
- A key or values saved while an Agent deploys: the deploy that ends `running` compares and queues a redeploy.

<a id="errors"></a>
## Errors
A run that cannot reach its Agent fails with a sentence a person can act on (`explain`, `occ_resources.reason`).
OCC error bodies are `{error: {code, message}, meta: {requestId}}`. Keys never appear in the text: the OCC client
masks `OCC_API_KEY` and, on a chat, the workspace's model key (in SSE errors and non-200 bodies); a failed run is
logged as redacted text plus the traceback frames, never the raw exception.
- OCC not set up: "OpenClaw Enterprise is not configured: OCC_URL and OCC_API_KEY (make oce-key, then stop and
  start oce-svc)"; not running: "OpenClaw Enterprise is not reachable: try again in a minute (development: make oce-up)".
- `OCC_URL` and `OCC_API_KEY` are read once per process. After `make oce-key`, stop and start oce-svc (`make oce`).
- **No OpenAI credits** (seen live): the deploy fails at OCE's startup model check, `RUNTIME_MODEL_PROBE_FAILED` with
  cause `PROBE_STATUS` / `billing` (OpenAI 429 `insufficient_quota`). The Agent turns `failed`, `system.status`
  shows the error, and runs say "OpenAI says the account behind this workspace's key has no credits left. Add
  credits at platform.openai.com (Billing), or save a key from an account that has credits, then try again". The
  same in a chat answer → "OpenAI says this workspace's key has no credits left: add credits at platform.openai.com
  (Billing), then try again".
- A deploy that OCC itself refuses (its 401 or 403) is not blamed on OpenAI: "OpenClaw Enterprise refused
  OCC_API_KEY: run make oce-key, then stop and start oce-svc (make oce)", or the key lacks operate on the Agent.
- Wrong OpenAI key, rate limit, a model the key cannot use, and OpenClaw's 10-minute pause after a refused key each
  have their own sentence. A provider 401 is read as a wrong key only when the number stands alone in the agent's
  error (not inside a token count or a request id).
- OCC HTTP status on chat: 401 "OCC_API_KEY refused: run make oce-key, then restart oce-svc", 403 key lacks operate
  on the Agent, 404 Agent gone (being recreated), 408/413 request too large, 501 compute driver has no HTTP chat,
  503 Agent stopped or deploying, 502 or a stream without `[DONE]` "the reply was cut off (agent redeployed or OCC
  deadline): send it again", 504 no answer in time. Nothing is retried automatically.
- `agents.upsert` answers `-32013` when OCE did not take a new agent, `-32012` when OpenAI is not set up for it
  (work-svc: 503 / 400). `agents.enhance_prompt` answers `-32013` when OpenAI refuses or does not answer (no
  credits, wrong key, rate limit, not reachable, too slow, no usable profile).

<a id="status"></a>
## Status
`system.status {workspace_id?}` (work-svc `GET /api/v1/agentic/status` passes the caller's workspace, so nobody
sees another workspace's agents):
```
{"oce": {"connected": true, "occ_url": "http://127.0.0.1:3000", "health": "ok", "installation_id": "…",
         "console_url": "https://console…/console/agents?namespace=ns_…",
         "namespace": {"id": "ns_…", "name": "dw-0193…"}},
 "sandbox_image": "doublea-sandbox:0.177.4", "openai_key_fallback": false, "workers": 9,
 "slots": {"max": 2, "running": 1},
 "models": [{"id": "gpt-5.6-terra", "efforts": ["low", "medium", "high"], "default_effort": "medium", "default": true}],
 "agents": [{"key": "planner", "name": "Planner", "model": "gpt-5.6-terra", "effort": "medium",
             "agent_id": "agt_…", "namespace_id": "ns_…", "state": "running", "reason": null,
             "revision": "rev_…", "error": null, "in_flight": 0, "last_used_at": "…",
             "console_url": "https://console…/console/agents/agt_…?namespace=ns_…"}]}
```
- `oce.health`: `ok`, or why not: `not configured`, `unreachable (make oce-up)`,
  `OCC_API_KEY refused (make oce-key, then stop and start oce-svc)` (`GET /installation`, 5 s). Not connected, or no
  `workspace_id` → `agents` is `[]`, `namespace` is null and `slots.running` is 0.
- `oce.namespace`: the workspace's Namespace as OCE names it (`dw-<hex>-2` after a Console delete); null until the
  first sync made one.
- `models`: from the workspace's own settings (never from OCE).
- `agents`: one item per **active** agent of this workspace. `state`: `absent` (not in OCE now; `reason` says why:
  "Set up OpenAI first", "Enable a model first", the settings could not be read, or "not made yet: OpenClaw
  Enterprise gets it at the next sync"), `stopped`, `deploying`, `running`, or `failed` (`reason` in words, `error
  {code, message, detail}`). Read live from OCC with one call; while OCC does not answer, as last saved.
  `in_flight`: runs using it (null if Redis is down).
- `slots.max` is `OCE_MAX_RUNNING_AGENTS`; `slots.running` counts running or deploying Agents over every workspace
  (a count only), and a failed one whose stop did not reach OCC yet.
- `workers`: the scheduler workers of this instance, `OCE_WORKERS` but at least `MAX_RUNS_PER_WORKSPACE` + 1 and one more than a control namespace may hold (R91; 9
  with the defaults).
- **Console links.** `console_url` is `<console>/console/agents?namespace=<namespace id>` (the Agents list) and per
  agent `<console>/console/agents/<agent id>?namespace=<namespace id>`. The Console opens on the Namespace `default`,
  which is empty, so the link names the workspace's own. `<console>` is `OCE_CONSOLE_URL`, else `OCC_URL`. On the
  local k3d cluster the Console has its own origin (`make oce-console` prints it): put that origin, without
  `/console/`, in `OCE_CONSOLE_URL`. Not yet opened live.

## Settings (.env)
| Key | Default | What |
|---|---|---|
| `OCC_URL`, `OCC_API_KEY` | | OCC API and its service key (`make oce-key`); both empty → OCE is off. Read once per process |
| `OCE_CONSOLE_URL` | empty = `OCC_URL` | where a browser opens the OCE Console (the links in `system.status`) |
| `OCE_MAX_RUNNING_AGENTS` | 2 | Agents running at once, over every workspace |
| `OCE_AGENT_IDLE_S` | 1800 | an unused Agent is stopped after this (the old name `OCE_VARIANT_IDLE_S` is still read) |
| `OCE_DEPLOY_WAIT_S` | 300 | a run waits this long for a free slot and its Agent's deploy together, then it is refused |
| `OCE_DEPLOY_TIMEOUT_S` | 900 | a deploy still not done after this counts as failed |
| `OCE_CHAT_HISTORY` | label | `label` or `replay` ([history](#history)) |
| `OCE_RECONCILE_S` | 600 | how often the registry and every workspace are synced into OCE again |

`NON_AGENTIC=TRUE`: oce-svc refuses every route and starts no OCE loop, so it makes no OCC call.

## Moving from R88 (one Agent per model) to R90
1. `make oce-migrate`: revision `a90c1e5d7b24` adds `workspace_id`, `model`, `effort` to `oce.agents`, empties
   `oce.occ_agents` and re-keys it by `(ws_key, agent_key)`.
2. Stop and start oce-svc and work-svc together (`agents.upsert` now needs `workspace_id`).
3. The first reconcile (5 s after start) removes the old `dw-<model>-<effort>` Agents and makes one stopped Agent
   per active agent. If OCC is down then, the old Agents stay until it is back.
4. Registry agents saved before this change have no workspace. The reconcile fills it from `agents.home`. Until then
   `runs.start` answers "agent '<key>' has no workspace yet: save the agent again".
5. `dw-livecheck` and `default` are not ours and stay.

## Run it locally
OCE runs on its own loopback-only k3d cluster `occ-dev-doublea` (occ requires the `occ-dev-` prefix), made by OCE's
`occ dev up` (Kubernetes-only profile; OpenShell is off: it needs AMD64 Linux). Nothing is installed globally.
- `make oce-tools`: k3d v5.8.3, helm v3.19.2, kubectl v1.35.0 into `.tools/bin` (sha256-checked).
- `make oce-src`: clone at the pinned commit into `.data/oce/src`, build `bin/occ` (Go cache in `.data/oce/go`).
- `make oce-up`: refuses when `NON_AGENTIC` is on. First run builds the OCE images from that commit; Docker Desktop
  needs about 12 GB memory (the runtime build alone needs ~4.4 GB of Node heap; at 7.6 GB it stops). Later runs start
  the stopped cluster (and re-check the node's DNS). Then `make oce-key` saves the bootstrap service key in `.env` as
  `OCC_API_KEY` (never printed); later runs keep a key that still works. After a new key, stop and start oce-svc.
  The bootstrap key expires 30 days after registration and the Console cannot issue keys. Renewal (still open: it
  needs the admin service principal ID, which the bootstrap files do not hold): `OCC_URL=… OCC_SERVICE_KEY_FILE=<current key file> .data/oce/src/bin/occ
  service-key create --service-principal ID --name NAME --expires-in-days 365 --out FILE`, then
  `OCC_KEY_FILE=FILE make oce-key`.
- `make oce-down` pauses it (also done by `make agentic-off`); `make oce-destroy CONFIRM=1` deletes the cluster and
  `.data/oce/state` (OCE's own `occ dev down`). `make oce-pods` lists pods.
- API: `http://127.0.0.1:3000` (oce-svc, with `x-api-key`). `make oce-check` checks the Console, the admin sign-in
  and the API key (prints no secret).
- DNS (macOS): Docker Desktop's VM resolver is unreachable from the k3d network, so image pulls stall; `oce-up.sh`
  gives a fresh node `1.1.1.1` unless `OCE_K3D_DNS_RESOLVER` is set. Restarting Docker Desktop stops the Compose
  infra: `make infra-up` brings it back (data kept).

**Console sign-in (operator only).** DoubleA users never need it: they use the app (Organization settings, chat,
runs). The Console shows the Namespace `dw-<workspace>`, one Agent per DoubleA agent (named by its key), deploys and
Credential Sources (no secret values). It opens on the Namespace `default`, which is empty: pick the workspace's
Namespace, or use the link in Organization settings → Agents.
1. Trust the CA once per fresh cluster: Keychain Access → login → import `.data/oce/state/browser-ca.crt` →
   "OCC development browser CA" → Trust → SSL: Always Trust; restart the browser. Check its SHA-256 first
   (`openssl x509 -in .data/oce/state/browser-ca.crt -noout -fingerprint -sha256`); remove it when you destroy the
   cluster. Firefox uses its own certificate store.
2. Open `https://console.occ-dev-doublea.oce.localhost:8443/console/` (`*.localhost` resolves to this Mac; no
   `/etc/hosts` line for password sign-in).
3. Sign in as `admin@development.openclaw.invalid`; the password is generated per install in
   `.data/oce/state/initial-admin-password` (`make oce-console` prints both paths).

**Keys.** The OpenAI key and GitHub App are set once per workspace in DoubleA (Organization settings); you never
type them into OCE. oce-svc copies the workspace OpenAI key into OCE as a Credential Source ([sync](#sync)). The
GitHub App stays in DoubleA: Codex code runs and context-svc get short-lived tokens from work-svc.

## Code map
| File | What |
|---|---|
| `utils/occ.py` | OCC HTTP client: envelope, errors, chat SSE, health; masks keys in every error text |
| `utils/occ_resources.py` | pure builders: names, an agent's Configuration values, fingerprints, readable deploy errors |
| `utils/occ_store.py` | rows of `oce.occ_namespaces` / `oce.occ_agents` and the registry reads the sync needs |
| `utils/occ_ops.py` | single OCC steps: Namespace, Source, make / change / remove one Agent with its Configuration |
| `utils/occ_sync.py` | `sync_workspace`, `drop`, `align`, `reconcile`, the reconcile loop |
| `utils/occ_agents.py` | `acquire`, slots, background redeploys, `status`, the idle loop |
| `utils/occ_deploy.py` | one deploy from the request to its end; follows deploys after a restart |
| `utils/occ_slots.py` | whose turn it is when every slot is busy |
| `utils/occ_locks.py` | Redis locks with an owner token, run leases |
| `utils/openai_text.py` | the prompt improver's direct OpenAI call, and the shared OpenAI refusal texts |

## Known limits
- A waiting or paused run holds the harness timeout for up to 1 hour ([runs.md](runs.md#timeouts)), but work-svc
  run tokens live 30 minutes (60 for code runs). After a longer wait work-svc refuses the run's tool calls as
  "invalid or expired run token".
- A run that waits for a free Agent slot keeps its scheduler worker and its run slots for up to
  `OCE_DEPLOY_WAIT_S` (300 s). oce-svc runs more workers than one workspace may hold, so one workspace alone
  cannot take them all; waiting runs of several workspaces together still can, and other runs then stay `queued`
  until one ends.
- A run that finds its Agent running on old values while another run is on it uses the Agent as it is: its
  `model` in `run.started` is then the new one although the answer comes from the old revision. The redeploy
  follows when the Agent is free.
- Codex approvals can still leave a `pending` approval row when the run ends during the wait.
- Tasks or agents proposed through `/mcp` are lost when another oce-svc process runs the run. Today oce-svc is one
  process, so it does not happen.

## Removed with OpenClaw (step 1)
- The gateway and its image pin, compose service, network `doublea_openclaw_edge`, config files and model-router
  runtime files (providers, agent models, policy, keys, generations, lock).
- The ingress console host and the `18789` API listener, with `OPENCLAW_GATEWAY_TOKEN`, `OPENCLAW_VERSION`,
  `OPENCLAW_URL`, `OPENCLAW_PORT`.
- The console gate in work-svc (`/console-auth/*`, the `dx_console` cookie, Cedar `openclaw.console`).
- `make agentic-up`, `agentic-down`, `openclaw-logs`, `openclaw-ui`. The OCE targets are in "Run it locally" above.
- Left on disk: `.data/openclaw/runtime` and the Docker volume `doublea_openclaw` (volumes are never deleted). An
  existing `.env` may still hold `OPENCLAW_*` / `CONSOLE_URL` lines: nothing reads them, delete them if you like.
