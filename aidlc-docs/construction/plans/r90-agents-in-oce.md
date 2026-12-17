# R90: every DoubleA agent is its own Agent in OpenClaw Enterprise

Requirement: R90. Design: [r90-agents-in-oce-design.md](r90-agents-in-oce-design.md). Before it: R88 step 3
([r88-openclaw-enterprise.md](r88-openclaw-enterprise.md)) kept one OCE Agent per enabled model + effort, shared by
all agents. The 34 review findings fixed in the same change:
[r88-step3-review-findings.md](r88-step3-review-findings.md).

How it works now: [services/oce-svc/docs/oce.md](../../../services/oce-svc/docs/oce.md).

## Decisions (as the design recommends)

1. The **model and effort belong to the agent**. On OpenClaw Enterprise a chat's own choice is only reported
   (`requested_model`, `requested_effort` in `run.started`).
2. The OCE Agent is **named by the agent key** (`planner`). The display name is inside the Agent.
3. **A new agent is made in three places or in none**: work-svc, oce-svc, OpenClaw Enterprise. When OCE is down or
   OpenAI is not set up, "+ New agent" fails with a clear text.

## What was built

A box is ticked when the part's report and the code show it. Tests: oce-svc 363 passed (197 before R90), work-svc
294 passed (269 before). All of them run against a fake OCC and a fake oce-svc.

### A. oce-svc: OCE resources, sync, slots
- [x] Migration `a90c1e5d7b24` written: `oce.agents` gets `workspace_id`, `model`, `effort`; `oce.occ_agents` is
      emptied and re-keyed to `agent_key`, unique per workspace.
- [x] One Configuration + one Agent per active agent, named by the key, in the Namespace `dw-<workspace id>`
      (`utils/occ_resources.py`, `occ_ops.py`, `occ_sync.py`). Name and description in
      `agents.entries.main.identity`.
- [x] The sync never deploys a stopped Agent. It removes the Agents of disabled agents and the old
      `dw-<model>-<effort>` Agents.
- [x] Reconcile: asks work-svc `agents.home`, makes the registry follow it (`align`, rows older than 120 s), drops
      the old shared `dw-env` Namespace, then syncs every workspace. First pass 5 s after start, then every
      `OCE_RECONCILE_S`.
- [x] Slots (`utils/occ_agents.py`): deploy at the first run, at most `OCE_MAX_RUNNING_AGENTS` running, stop the
      Agent unused longest, wait when all are busy (`OCE_DEPLOY_WAIT_S`), no fallback to another agent.
- [x] A failed deploy is stopped at once and tried again at most once per 60 s.
- [x] Idle stop after `OCE_AGENT_IDLE_S` (the old name `OCE_VARIANT_IDLE_S` is still read).
- [x] Locks with an owner token that is renewed; run leases of 90 s renewed every 30 s (`utils/occ_locks.py`);
      orphan deploys are followed again after a restart (`utils/occ_deploy.py`).

### B. oce-svc: registry and run path
- [x] `agents.upsert {agent, workspace_id, created_by}`: registry, then OCE. New agent: all or none (`-32012`,
      `-32013`, registry put back). Edit: always saved, `oce.synced` says whether OCE has it.
- [x] `agents.disable {key, workspace_id}` removes the Agent from OCE, now or later.
- [x] `agents.list {workspace_id?}`; rows carry `workspace_id`, `model`, `effort`, `can_propose_agents`.
- [x] `runs.start` refuses an agent of another workspace, or one with no workspace yet.
- [x] The run uses its agent's own Agent, model and effort (`models.route(agent=…)`); new event `agent.deploying`;
      `run.started` has `agent_key` and `revision`.
- [x] The OCC session is per workspace, agent, person, conversation and Agent revision.
- [x] The prompt improver calls OpenAI directly (`utils/openai_text.py`): no OCE Agent, works with zero agents.
- [x] `models.sync` carries key and model changes to every agent's Agent; it deploys nothing by itself.
- [x] `system.status`: OCE health, Namespace, slots, one line per active agent, Console links (`OCE_CONSOLE_URL`).

### C. work-svc
- [x] `PUT /agentic/agents`: users row first, oce-svc `agents.upsert` last, then commit; rollback when oce-svc says
      no (503 / 400); `agents.disable` as the undo when the request fails later.
- [x] `DELETE /agentic/agents/{key}` sends `workspace_id`; the Agent leaves OCE.
- [x] New fields `model`, `effort`, `can_propose_agents` (`AgentIn`, `AgentDetailOut`); `oce` in the answer of a
      save.
- [x] "May design new agents" only for workspace admins (403 for others; a field that is not sent keeps the value).
- [x] RPC `agents.home` for oce-svc's reconcile.
- [x] `GET /agentic/agent-proposals/designer` (409 with a plain text when no agent has the flag).
- [x] A `conversation` sent to `POST /agentic/runs` is stored as `<caller id>:api:<value>`.

### D. Tools and knowledge
- [x] Tools `knowledge_search` and `graph_neighbors` (`features/context_tools.py`), behind Cedar `context_read`;
      results cut at 12,000 characters.
- [x] context-svc `context.search` and `context.neighbors`, with the same Cedar guard as `context.issue` (built by
      the context-svc session).
- [x] `agents_propose` for an agent with "May design new agents" and `context_read`.

### Review fixes (R88 step 3)
- [x] All 34 findings of [r88-step3-review-findings.md](r88-step3-review-findings.md) are reported fixed, with
      tests. The ones that change behaviour:
  - a conversation is bound to the person: a run only gets earlier turns that the same person started;
  - the harness timeout is held while a run waits for a person (1 hour at most); an approval that nobody answers
    in 15 minutes is a decline; a run that ends closes its open approval;
  - a pause holds the tool calls that have not started;
  - the tool limit stops the run: past `max_tool_calls` the model gets one more answer, then the run fails;
  - a Stop during a deploy or a wait for a slot ends the run; a run stopped in the queue never starts;
  - the workspace's model key is masked in every error text, event and log line of a run.

### E. Docs
- [x] `services/oce-svc/docs/`: `oce.md`, `data.md`, `api.md`, `runs.md`, `harness.md`, `prompts.md`.
- [x] `specs/`: `oce-svc.md`, `agent-runs.md`, `api.md`, `auth.md`, `frontend.md` (the backend contract only),
      `rag-and-impact.md`, `local-dev.md`; `spec.md`, `index.md`.
- [x] `.env.example`: `OCE_AGENT_IDLE_S`, `OCE_CONSOLE_URL`.
- [x] docs-site, English and Japanese: agents (overview, runs, prompts, tools, live control), auth/agents, config
      (oce, integrations), overview (index, services, status), data (index, migrations, redis), api (index,
      rpc-oce, rpc-work `agents.home`).

## Review fixes (2026-12-17)

An adversarial review of the R90 build found 30 defects, each checked by a verifier:
[r90-review-findings.md](r90-review-findings.md). All 30 have a fix in the code and a test. Tests now: oce-svc 416
passed (363 before), work-svc 304 passed (294 before). Nothing in the database changed (no migration).

### Fixed
- [x] **Create and edit** (work-svc + oce-svc):
  - `agents.upsert` takes `new` (true when work-svc has just made the `users` row). A registry row that a failed
    create left gives the new agent nothing: no flag, no model, and a leftover of another workspace that is not
    active moves to the caller (KEY-BURNED-AFTER-FAILED-CREATE, GHOST-REGISTRY-ROW).
  - `PUT /agentic/agents` takes `create`. With `create: true` an existing key of this workspace answers 409
    "'<key>' is taken: pick another key"; accept a proposal always creates (CREATE-OVERWRITES-EXISTING-KEY,
    server side).
  - The 503 of a new or re-enabled agent is oce-svc's own sentence ("<why>: the agent was not created", or "was
    not enabled again"), not one fixed text (NEW-AGENT-REASON-LOST, NOT-CREATED-TEXT-HIDES-REASON).
  - Two saves of one agent at once run one after the other (CONCURRENT-EDITS-502).
  - Disable succeeds when oce-svc is down or has no row for the key (DISABLE-NEEDS-OCE-SVC).
- [x] **The sync:**
  - One agent that OCC refuses no longer stops the sync of the others; the answer has `errors: {key: why}`
    (ONE-AGENT-ERROR-ABORTS-WORKSPACE-SYNC).
  - An old Agent that OCC is still deleting gives "the old Agent '<key>' is still being removed from OpenClaw
    Enterprise: try again in a minute" instead of two long waits; the fake OCC now deletes asynchronously
    (FAKE-DELETE-IS-INSTANT).
  - The 120 s grace of `align` uses the database clock only (ALIGN-GRACE-TWO-CLOCKS).
  - A `${NAME}` in an agent's name or description is escaped, so OpenClaw never fills in an environment variable
    such as the model key (ENV-REF-IN-NAME).
- [x] **Slots and deploys** (SL-1 to SL-7, SL-9, STALE-AGENT-WRONG-MODEL):
  - A running Agent on old values is deployed again before a run uses it.
  - A deploy that a newer one replaced (`REVISION_SUPERSEDED`) or that a stop ended (`REVISION_STOPPED`) is not
    stored as a failure.
  - A failed deploy whose stop did not reach OCC keeps its slot until the stop is taken.
  - A lost run lease is written again.
  - No busy loop when a deploy has nobody following it, and no second deploy from a stale row or an old
    fingerprint.
- [x] **Scheduler** (SLOT-COUNTERS-OUTLIVED-AND-LEAKED, SL-10, SL-8 in part):
  - The slot counters live as long as the run.
  - A slot is given back exactly once (`oce:slot:<run>`), also by `recover`.
  - `recover` looks once more 40 s after start.
  - At least `MAX_RUNS_PER_WORKSPACE` + 1 workers (5 by default).
- [x] **Runs:**
  - The history mark moves only after OCC sent something, and never back; two runs of one conversation at once
    send the history once (HISTORY-MARK-NOT-TIED-TO-AN-ANSWER, HISTORY-TWO-RUNS-AT-ONCE).
  - A declined tool call counts against the tool limit, so the run never fails on the limit before the model was
    told (TOOL-LIMIT-ENDS-WITHOUT-WARNING).
  - "Propose tasks" really waits 180 s and answers 504 when the run is not done (PROPOSE-WAIT-CUT-AT-120S).
  - A chat answer over 20,000 characters is saved whole (CHAT-REPLY-CUT-AT-20K).
- [x] **Agent proposals:** checked when the agent makes them and at every read: profile fields in their own shape,
      only skills that exist, only a harness an agent may propose. A bad row can be listed and rejected; accept
      answers 422 instead of 500 (PROPOSAL-POISON, ACCEPT-500-ON-BAD-SKILLS).
- [x] **Docs:** `services/oce-svc/docs/` (oce, api, data, runs), `specs/` (api, agent-runs, auth, oce-svc) and the
      docs-site pages, English and Japanese (agents: index, runs, tools, live-control; auth/agents; api/rpc-oce;
      data/redis; reliability: capacity, bottlenecks, resilience; math/littles-law).

### Left
- [ ] **Frontend:** "+ New agent" does not send `create: true` yet, so a create from the browser can still
      overwrite an agent with the same key. `agentSave.ts` must send it and the API client must be generated
      again; its comment still quotes the old fixed 503 text.
- [ ] **SL-8 (design change):** a run that waits for a free Agent slot keeps its scheduler worker for up to
      `OCE_DEPLOY_WAIT_S`. Waiting runs of several workspaces can still hold all 5 workers. The real fix is to put
      the run back in the queue.
- [ ] **STALE-AGENT-WRONG-MODEL, the rest:** with another run on the stale Agent, the new run uses the old
      revision and reports the new model. The deployed model is not stored.
- [ ] A pause before OCC sent anything, then resume, sends only "Continue where you stopped."; the first messages
      are not sent again.
- [ ] A run paused before its first request keeps the first-request lock; other runs of that conversation wait 20 s
      each, then go on.
- [ ] A process killed in the moment between taking a run slot and claiming the run leaves one counted slot until
      the counters expire.
- [ ] A `REVISION_SUPERSEDED` deployment with no newer revision in OCC's list is polled until the deploy timeout
      (real OCC cannot produce it).
- [ ] A disabled agent whose teardown hangs in OCC costs each sync up to 2 x 60 s under the workspace lock (as
      before the review).
- [ ] Not run against Postgres (unit tests only): the two new statements in `utils/occ_store.py` and the row lock
      in `agents.upsert`.

## Still open

- [x] **The migration is applied** (2026-12-17, head `a90c1e5d7b24`; oce-svc restarted, work-svc reloaded) to the local database (`make oce-migrate`), then oce-svc and work-svc are
      stopped and started. Until then the new code reads columns that the database does not have yet.
- [x] **Live check against OCE** (2026-12-17, through the app on localhost:5173 and OCC's API, see "Live check" below): after the first reconcile, the Namespace `dw-<workspace id>` shows one
      Agent per active agent, named by its key; the old `dw-env` Namespace is empty; the links on the status page
      open the right pages.
- [x] **The frontend part** (owned by the frontend session): Model and Effort in the agent form, the admin-only
      "May design new agents" box, the OCE badges and Console link on the agents list, the read-only model in the
      chat, the "Starting…" and "Waiting for a free agent slot…" lines, "Ask" through the designer route.
      Done 2026-12-17, on the synced SDK (`frontend/src/api/queries/oce.ts`); see specs/frontend.md "Agents in
      OpenClaw Enterprise (R90)".
- [ ] **A real chat turn** on OpenClaw Enterprise. Blocked: the OpenAI account has no credits, so OCE's startup
      model check fails the deploy.

## Not verified live

Everything in OCE is tested against a fake OCC only. Not yet seen on the real one:

- `agents.entries.main.identity.description` is accepted by OCC;
- the adoption of a deploy after a restart through the Agent's revisions list;
- the stop right after a failed deploy;
- the Namespace name `dw-<hex>-2` after a Namespace was deleted in the Console;
- the prompt improver against the real OpenAI API;
- the Console links. Locally the Console has another origin than `OCC_URL`, so `OCE_CONSOLE_URL` must be set to
  the origin that `make oce-console` prints; with the default the links probably open the API host.

## Known limits

- Run tokens live 30 minutes (60 for code runs), but a run may now wait for a person for up to 1 hour. After a
  longer wait work-svc refuses the run's tool calls.
- Codex's own approvals are not closed when the run ends (the `oce` ones are).
- Cedar checks the knowledge tools per workspace, not per team.
- An agent saved before R90 has no workspace in the registry until the first reconcile, or until it is saved
  again; `runs.start` refuses it with "save the agent again".
- `agents.home` never lists the key `orchestrator`, so an old `orchestrator` registry row is disabled by the first
  reconcile.

## Live check (2026-12-17)

Done through the app (localhost:5173, `NON_AGENTIC=FALSE`) and read back from OCC's API, Postgres and `kubectl`:

- The first reconcile after the migration removed the old Agent `dw-gpt-6-luna-minimal`; its failed pod is gone.
- "+ New agent" (Planner, "May design new agents" ticked) → `users` row + member, registry row (workspace id, flag
  true) and OCC Agent `planner` (embedded, stopped) in `dw-01a27ee6…`. The UI showed "In OpenClaw: stopped".
- OCC accepted `agents.entries.main.identity.name` and `.description`; only `${OCE_MODEL_API_KEY}` is in the values.
- Rename to "Planner Pro" → Configuration generation 2 with the new name. No deploy.
- A chat → "Starting Planner Pro in OpenClaw Enterprise…", then the deploy failed with
  `RUNTIME_MODEL_PROBE_FAILED` / `billing` (no OpenAI credits). The chat and the agent badge showed the credits
  message, the Agent went back to `stopped` in OCC and no agent pod was left.
- Disable → the Agent, its Configuration row and the `occ_agents` row are gone; the registry row is `disabled`.
- `GET /agentic/status` → connected, slots 0 of 2, the Console link with `?namespace=<id>`.
- The test agent, its chat and its run were removed afterwards (the workspace has no agents again).

Not checked live: the Console page itself (it needs the admin sign-in), a successful deploy and a chat answer
(no credits), the `dw-<hex>-2` name, adopting a deploy after a restart.

### Live re-check after the review fixes (2026-12-17)

A second test agent through the app, with no warning or error in the oce-svc log: create (a description with
`${OCE_MODEL_API_KEY}` was stored as `$${OCE_MODEL_API_KEY}` in OCE, so it stays plain text), edit ("May design
new agents" saved through the new row lock), a chat (the deploy failed on billing, the credits message was shown,
no pod was left), disable (the Agent left OCE). The test agent was removed again. Not exercised live:
`create: true` → 409 (the frontend does not send the field yet) and the new 503 sentences (OCE was up).
