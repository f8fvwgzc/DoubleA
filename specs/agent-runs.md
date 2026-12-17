# Agents: lifecycle, runs, tools, prompts

How agents are created, called and kept inside Cedar. Service view: [oce-svc.md](oce-svc.md).
Requirements: R23, R24, R32, R33, R35, R36, R46, R88, R89, R90.

## 1. People create agents (R23, R46, R89)
1. **Start: no agents.** A workspace starts with none (R89). Nothing seeds or re-creates `planner`, `assistant`,
   `coder` or `orchestrator`: oce-svc seeds only harness profiles (§4) and skills, `make seed` creates no agent
   users, and `GET /api/v1/agentic/agents` writes nothing and may answer `[]`. Where a doc shows a key like
   `planner`, it is an example agent that someone created.
2. **Create (R90: three places or none).** A workspace admin (`agent.manage`) or an owner of every team the agent
   joins (`agent.create`, R46), with `team.invite` on each team, clicks "+ New agent" in Organization settings →
   `PUT /api/v1/agentic/agents`. work-svc: Cedar checks, reserved key and key clash (409), reserve the `users` row,
   home membership, name and teams (flushed, not committed), then oce-svc `agents.upsert {agent, workspace_id,
   created_by, new}` as the **last step**, then commit. `new: true` goes with a key that had no agent user until
   now: oce-svc then takes nothing over from a registry row that a failed create left (no flag, no model, and a
   leftover of another workspace that is not active moves to this one). A body with `create: true` ("+ New
   agent") is never an edit: 409 "'<key>' is taken: pick another key" when an agent of this workspace has the key
   (the frontend does not send it yet). oce-svc writes its registry (prompt version, skills, harness,
   model, effort) and makes the agent's own Agent in OpenClaw Enterprise: one Configuration + one Agent named by the
   agent key, in the workspace's Namespace `dw-<workspace id>`, **stopped** (it is deployed when a run first needs
   it). OCE down or busy → oce-svc puts its registry back and answers `-32013`; work-svc rolls back and answers 503
   with oce-svc's own sentence ("<why>: the agent was not created"). OpenAI not set up → 400. If work-svc fails
   after oce-svc took the agent, it calls `agents.disable` (best effort); oce-svc's reconcile repairs the rest.
   The agent's harness (§4) decides its runtime (R88): OpenClaw Enterprise for chat and plan, Codex for code. The
   key `orchestrator` is reserved (409).
3. **Edit / disable.** `PUT` again (a changed prompt = new prompt version; old runs keep theirs). The form has the
   agent's **Model** and **Effort** ("Workspace default" = null) and, for workspace admins only, "May design new
   agents". A changed name, description, model or effort changes the Agent's Configuration in OCE; a prompt or skill
   edit changes nothing there (the prompt travels with each chat request). When OCE is down an edit still saves and
   the answer says `oce.synced = false`; the reconcile finishes it.
   `DELETE /api/v1/agentic/agents/{key}` → `users.is_active = false`, then oce-svc `agents.disable {key,
   workspace_id}`: the registry row turns `disabled` and the Agent leaves OCE (later when OCE is down or a run
   still uses it), then commit. When oce-svc is not reachable or has no row for the key, work-svc commits anyway
   and the reconcile does oce-svc's part later. There is no hard delete; an admin's save enables the agent again and makes a new
   Agent.
4. **Agent proposals (R32, R90).** A workspace admin ticks "May design new agents" on any agent (the registry flag
   `can_propose_agents`; a caller without `agent.manage` who sends true or false gets 403; null or a field that is
   not sent keeps the stored value). That agent gets the tool `agents_propose` while Cedar gives it `context_read` → an
   *agent proposal* in oce-svc (key, name, role, prompt, skills, harness profile, teams); it can read the workspace,
   it cannot create. "Ask" in the UI asks `GET /api/v1/agentic/agent-proposals/designer` for the designer: the
   oldest active agent with the flag that can chat (not a Codex agent); none → 409 "No agent may design agents yet:
   tick 'May design new agents' on an agent". A person accepts with
   `POST /api/v1/agentic/agent-proposals/{id}/accept` → the same path as step 2 (so the new agent is in OCE like
   any other), then the proposal is marked accepted (teams not in the workspace → 422; a rejected proposal → 409).
   An accepted agent never gets the flag by itself, and the key `orchestrator` cannot be proposed.
   A model writes the proposal, so oce-svc checks it at `agents_propose` and again every time it is read: only the
   profile fields in their own shape, only skills that exist (the tool refuses an unknown skill and lists the ones
   that exist), only the harness `chat-safe`, `plan-safe` or `code-sandboxed` (else `chat-safe`). A proposal that
   still cannot become an agent → accept answers 422 "the proposal is not valid: reject it".

Agents never create or manage agents: `agent.cedar` forbids `manage`/`create` for every agent.

**Who keeps the three places in line.** work-svc's `users` row says whether an agent exists and is active. Every
`OCE_RECONCILE_S` oce-svc asks work-svc `agents.home {}` (`[{key, workspace_id, user_id, is_active}]`, committed
rows only; the key `orchestrator` is never listed) and makes its registry follow (rows older than 120 s: missing or
inactive there → `disabled`, active there → `active`), then syncs every workspace into OCE
([oce.md](../services/oce-svc/docs/oce.md#reconcile)).

## 2. Every agent call is a run (R35)
Triggers: chat message, "Propose tasks", "Run task", @mention in a comment, issue assigned to an agent.

**Which agent (R89).** No route assumes a key. The caller sends `agent_key`, or work-svc picks the workspace's first
agent that fits (`features/agent_pick.py`: code → an agent on a Codex harness first; chat and propose → not a Codex
agent, chat prefers harness output `text`, propose `json`), or answers 409 "No agent yet: create one in Organization
settings → Agents". Table and texts: [api.md](api.md#agent-runs-rest-work-svc-agentic-r35-r55).

1. **work-svc checks Cedar twice:** the person may `agent.use` here; the agent itself may do the action
   (e.g. `task.write`). Then `authz.rules(agent, scope)` → `tools_allow`, `tools_deny`, `actions`.
2. **work-svc mints a run token:** JWT, `typ=agent_run`, `sub` = agent user id, `ws`, `run`, `project?`,
   `issue?`; `exp` 30 min (60 for code runs). It is identity only: Cedar decides each call.
3. **work-svc → oce-svc `runs.start`** `{run_id, workspace_id, agent_key, agent_user_id, kind, input, trigger, rules,
   run_token}` → returns at once (`queued`). Refused there when the workspace has no OpenAI connection (R59), when
   the agent belongs to another workspace, or when it has no workspace yet (saved before R90: "save the agent
   again").
4. **oce-svc schedules and assembles** (§5): a worker takes the run when a slot is free and claims it (`queued →
   running` in one conditional write, so a run canceled in the queue never starts). The runner comes from the
   harness:
   - `oce` (chat, propose, plan on OpenClaw Enterprise, R88, R90): the run uses **its agent's own OCE Agent**, leased
     for the run. The **model and effort are the agent's** (else the workspace default); what the chat asked for is
     only reported in `run.started` (`requested_model`, `requested_effort`). A stopped Agent is deployed first: with
     a free slot at once, else after the running Agent unused longest (and with no run in flight) is stopped, else
     the run waits. The chat shows `agent.deploying` (`reason` `starting` or `waiting`). After `OCE_DEPLOY_WAIT_S`
     (300 s) the run fails with "all agent slots are busy: try again". A run never moves to another agent's Agent,
     and a Stop during the wait ends the run. An Agent that runs on old values (a model, effort or key change not
     deployed yet) is deployed again before the run uses it, unless another run is on it.
   - `codex` (code, in a per-run sandbox container): model = the run's, else the agent's, else the harness's, when
     the admin enabled it (R59). GitHub access for code runs comes from work-svc `secrets.run_credentials` (run
     token) and stays on the host ([github-app.md](github-app.md)).

   A context pack comes from context-svc for runs on an issue.
5. **Tool calls** go to the oce-svc tool bridge (§3), never straight to a database.
6. **Events** `run.started`, `delta`, `tool.call`, `tool.result`, `approval.needed`, `artifact`, `run.finished`
   go to Redis stream `oce:run:<id>:events` and `oce.run_events` with a per-run `seq`. work-svc relays them to the
   UI over resumable SSE (`GET /api/v1/agentic/runs/{id}/stream`, `Last-Event-ID`). The UI names a run by its
   number ("Run #12", R79; `GET /api/v1/agentic/runs/by-number/{n}`), never by its id. Full list and live control
   (stop, pause, resume, insert a message): [oce-svc docs/runs.md](../services/oce-svc/docs/runs.md).
7. **Results come back only through work-svc RPC:** proposals, comments (`issues.add_agent_comment`), artifacts
   (`artifacts.create`, MinIO), PR links (artifact kind `pull_request`).
8. **Approvals.** If the harness needs a human, `approval.needed` shows in the UI; the answer goes
   UI → work-svc `POST /api/v1/agentic/runs/{id}/approvals/{approval_id}` → oce-svc `runs.approve`. The harness
   timeout is held while a run waits for a person (an approval or a pause), for 1 hour at most. A run that ends
   while an approval is open closes it as `cancel`.
9. **Conversations are bound to the person.** A chat's earlier turns are only the runs the same person started in
   that conversation, and the OCC session is per workspace, agent, person, conversation and Agent revision. A
   `conversation` sent to `POST /api/v1/agentic/runs` is stored as `<caller id>:api:<value>`, so nobody can name
   someone else's chat. The mark of what a session already holds moves only once OCC sent something in a run, and
   never back; two runs of one conversation at once send the history once
   ([oce.md](../services/oce-svc/docs/oce.md#history)).

**N agents, N OCE Agents (R90).** Each agent has its own Agent and Configuration in OCE, but they hold only what OCE
fixes per Agent: name, description, model, effort and the provider (never the key itself). oce-svc still sends the
agent's assembled system prompt and the Cedar-filtered tool list on every call. Redis limits concurrent runs per
workspace and per agent; extra runs wait in a queue. At most `OCE_MAX_RUNNING_AGENTS` Agents (pods) run at once,
over every workspace; an Agent unused for `OCE_AGENT_IDLE_S` is stopped.

## 3. Tools and Cedar (R33)
One tool list (`app/features/tools.py`). Codex gets them from oce-svc `/mcp` with a random per-run bridge key, so
the run token never enters the sandbox. `oce` runs send them to OCC as client function tools and run each call in oce-svc (R88: OpenClaw's own tools are
off in every Agent; `web_search` goes out as `doublea_web_search`).
oce-svc offers only the tools the run's rules allow (first filter); work-svc checks Cedar again on every call with the agent as principal (the real
decision). Every call counts against the harness `max_tool_calls`, also one the person declined; past it the calls
get a limit error and the model gets one more answer, then the run fails with "tool call limit reached (N)". Once
the limit is used up nobody is asked to approve a call.

| Tool | Calls | Cedar action |
|---|---|---|
| `issues_get`, `issues_list` | work-svc `issues.get`, `issues.list` | `tool.context_read` to offer, `issue.read` per call |
| `context_issue` | context-svc `context.issue` | `tool.context_read` |
| `knowledge_search {query, kinds?, limit ≤ 10}` (R90) | context-svc `context.search` (RAG over the workspace's knowledge) | `tool.context_read` (context-svc asks Cedar again for the agent) |
| `graph_neighbors {label, id, limit ≤ 50}` (R90) | context-svc `context.neighbors` (what is linked to one node) | `tool.context_read` (the same) |
| `issues_comment` | work-svc `issues.add_agent_comment` | `comment.create` |
| `tasks_propose` | returns into the run (a person accepts) | `task.write` |
| `artifacts_save` | work-svc `artifacts.create` | `artifact.create` |
| `agents_propose` (only an agent with "May design new agents", `can_propose_agents`) | `oce.agent_proposals` (a person accepts) | `tool.context_read` |
| `teams_list`, `teams_get`, `projects_list`, `tasks_list` (R86) | work-svc `teams.list`, `teams.get`, `projects.list`, `tasks.list` | `tool.context_read` to offer; `team.read` / `project.read` / `issue.read` per call |
| `teams_create`, `projects_create`, `issues_create`, `issues_update`, `tasks_create`, `tasks_update` (R86) | work-svc `teams.create`, `projects.create`, `issues.create`, `issues.update`, `tasks.create`, `tasks.update` | `team.create`, `project.create`, `issue.create`, `issue.update`, `task.write`: for the agent **and** the person who started the run |
| repo write (Codex) | git on the host with a one-repo token | `tools.write` on the Project |
| shell / exec / spawn | Codex in the sandbox container | `tools.run` on the Project (own projects only, R54) |

work-svc RPC methods that act *as* an agent take `run_token` (not a bare `agent_id`), so oce-svc cannot pose as
another agent. The token also names the person who started the run (`by`); R86 writes need Cedar's yes for both, so
nobody gets more through an agent than they have (specs/auth.md). Agents are members like people (R23): adding an agent to a project is what opens `tools.write` there.

**Knowledge (R90).** OpenClaw Enterprise has no knowledge or retrieval service, and its pods cannot reach DoubleA's
services, so the graph and RAG stay in context-svc and reach an agent as the two client tools above. The workspace
and the agent id come from the run, never from the model. A result is cut at 12,000 characters (the tool result
says so). Known limit, as for `context_issue`: Cedar checks the workspace, not each team, so an agent on one team
can find text of another team in the same workspace ([rag-and-impact.md](rag-and-impact.md#7-how-agents-know-things-r74)).

## 4. Harness profiles (R36)
Rows in `oce.harness_profiles`; an agent points at one.

| Field | Meaning |
|---|---|
| `runner` | `oce` or `codex` (R88 renamed `openclaw` → `oce`) |
| `model`, `reasoning_effort` | Codex runs: used when neither the run nor the agent names a model, and only if the admin enabled them (R59). On `oce` the model and effort belong to the agent (R90) |
| `sandbox` | `read-only` / `workspace-write` (Codex) |
| `approval` | `every-write` / `on-request` / `never` |
| `network` | `off` / `on` (Codex sandbox) |
| `max_output_tokens`, `timeout_s`, `max_tool_calls`, `max_concurrent` | limits |

Seeds: `chat-safe` (oce), `plan-safe` (oce, JSON output), `code-sandboxed` (codex, workspace-write,
network off, approval every-write). The old `tools_allow` / `tools_deny` columns are dropped: tools come from Cedar.

## 5. Prompts and enhancement (R36)
Assembled per run, top to bottom; each layer is versioned and the run stores the hash of the result.

| # | Layer | From |
|---|---|---|
| 1 | Base: platform, safety, output contracts | `app/prompts/templates/base.md` |
| 2 | Agent profile: role, goals, do/don't, output format, examples | `oce.prompt_versions` (current) |
| 3 | Skills | `oce.skills` (SKILL.md bodies) |
| 4 | Harness: limits, approval, sandbox in words | harness profile |
| 5 | Rules: allowed tools and actions | Cedar via work-svc (`rules`) |
| 6 | Context pack: issue, project, related, code | context-svc |
| 7 | Input: the message, issue or task | the trigger |

**Enhancer** (`agents.enhance_prompt`): turns a rough description ("a QA agent that checks PRs") into a structured
layer-2 profile. The agent form calls it ("Improve with AI", New agent and Edit). A person always reviews the
diff before it is saved as a new version. It is one direct OpenAI call with the workspace's key and default enabled
model (R90): it uses no OCE Agent, so it works in a workspace with no agents. -32013 / work-svc 503 with a readable
reason when OpenAI refuses or does not answer (no credits, wrong key, rate limit, too slow).
