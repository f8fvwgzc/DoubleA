# oce-svc (phase 5)

The agent runtime. Chat and planning go to **OpenClaw Enterprise** (OCE, R88); code tasks run on the
**Codex app-server**. In DoubleA only work-svc calls it. Other projects use its control API `/v1` (R91:
[oce-control-api.md](oce-control-api.md), [OCE-API.md](../services/oce-svc/docs/OCE-API.md)). Off when `NON_AGENTIC=TRUE`.
Each workspace is an OCE Namespace `dw-<workspace id>` with its OpenAI key as a Credential Source. **Every active
DoubleA agent is one OCE Agent** in it, named by the agent key, with its own model and effort (R90; R88 step 3 had
one Agent per enabled model + effort, shared by all agents). The Agent is made when the agent is saved, deployed
when a run first needs it, removed when the agent is disabled; at most `OCE_MAX_RUNNING_AGENTS` (2) run at once. Runs
chat with their agent's Agent through the control plane OCC. Not yet run live (no OpenAI credits at the check;
R90 is tested against a fake OCC only) ([docs/oce.md](../services/oce-svc/docs/oce.md),
[R90 plan](../aidlc-docs/construction/plans/r90-agents-in-oce.md),
[R88 plan](../aidlc-docs/construction/plans/r88-openclaw-enterprise.md)).
Requirements: R23, R24, R31–R39, R53–R55, R59, R79, R88–R90. Runs, tools, prompts: [agent-runs.md](agent-runs.md). GitHub App:
[github-app.md](github-app.md).
Its own API and config docs live in `services/oce-svc/docs/` (R37).

```
browser ─► F5 ingress ─► work-svc :8100   REST, Cedar, users/agents, secrets
                            │ JSON-RPC /rpc   (only when NON_AGENTIC=FALSE)
                            ▼
                         oce-svc :8102     registry, prompts, harness, runs
                  ┌─────────┴──────────┐
                  ▼                    ▼
       OpenClaw Enterprise        Codex app-server in a per-run sandbox container (docker run -i --rm)
       chat · plan · propose      any language: edit · build · test   (oce-svc: clone, push, PR on the host)
       (OCC chat; R90: one Agent    (MCP /mcp, per-run bridge key)
        per DoubleA agent)
                  └──── tool calls ──► oce-svc tool bridge ─► work-svc /rpc   (agent run token → Cedar)
                                                           └► context-svc /rpc (context packs, R29; knowledge
                                                              search + graph neighbors, R90)
       oce-svc also: run queue + workers (more than one workspace may hold) + slots (Redis), live control
       (pub/sub), events (Redis stream + Postgres),
       model router (R59: only the models the workspace admin enabled; settings generation in Redis),
       OCE sync + reconcile/idle loops (R88, R90: Namespaces, keys, one Agent per agent in OCC; oce.occ_* tables;
       the reconcile asks work-svc `agents.home` which agents exist), prompt improver (one direct OpenAI call)
```

## Who owns what
| Thing | Owner | Store |
|---|---|---|
| Agent identity, workspace/team/project membership | work-svc | `users` (`kind = agent`), member tables (R23) |
| What an agent may do | work-svc Cedar | `policies/*.cedar` (R22, R24) |
| Agent profile + prompt versions, skills, harness profiles, the agent's model and effort, "May design new agents" | oce-svc | `oce` schema (`oce.agents`) |
| The agent's Agent, Configuration and the workspace's key in OpenClaw Enterprise | OCE, kept in line by oce-svc | OCC; what exists: `oce.occ_namespaces`, `oce.occ_agents` |
| Runs, run events, approvals, agent proposals | oce-svc | `oce` schema; live events in Redis |
| GitHub App private key | work-svc | encrypted, never returned (R34) |
| Knowledge, code graph, search | context-svc | Neo4j + pgvector (R29, R30) |

## Database (R38) — decision
| Option | Verdict |
|---|---|
| A. oce-svc reads/writes work-svc tables | **No.** Bypasses Cedar and couples two services to one schema. |
| B. Same Postgres server, own `oce` schema + own DB role, own Alembic | **Yes.** One container locally, one Flexible Server on Azure; clean ownership; easy to split later. |
| C. Separate Postgres instance | Not now. Extra ops cost for no gain at this size. |
| D. No DB (runtime state + Redis only) | No. Loses agent registry, prompt versions, run audit. |

- Rules for B: no FKs or joins across schemas; link to work-svc by id only (`agent_user_id`, `workspace_id`,
  `issue_id`). The `oce` role has rights on schema `oce` only. Schema changes by Alembic (no `create_all`).
- **Run numbers (R79).** A run's id (UUID) stays internal; people see `runs.number` ("Run #12"), unique per workspace.
  `runs.start` takes it from `oce.run_counters` (one row per workspace, bumped by an upsert that locks the row until
  commit), so numbers are never handed out twice or reused. `runs.by_number` finds a run from it. Migration
  `879cf3a38b36` numbered the existing runs by `created_at`.
- **No pgvector in oce-svc.** Memory/knowledge for agents comes from context-svc (R29). Redis holds live run
  streams (`oce:run:<id>:events`), concurrency slots, leases, control pub/sub, the run queue and the OCE locks and
in-flight sets
([docs/data.md](../services/oce-svc/docs/data.md)).

## Local run (R31)
- No OpenClaw: R88 step 1 removed the gateway, its compose service, network, ingress console and API listener,
  config and model-router runtime files. OCE runs locally on k3d (`make oce-up`, step 2); oce-svc reaches it with
  `OCC_URL` + `OCC_API_KEY` (step 3; read once per process: after `make oce-key` stop and start oce-svc). Without
  them chat and plan runs fail with "not configured" and "+ New agent" answers 503 with oce-svc's own sentence
  about why: an agent is made in work-svc, oce-svc and OCE, or nowhere ([docs/oce.md](../services/oce-svc/docs/oce.md#agents)).
- The sandbox image `doublea-sandbox:0.177.4` is built by `make sandbox-image` (profile `sandbox`), Codex from npm
  `@openai/codex@$(CODEX_VERSION)`.
- OpenAI keys come from Organization settings via the model router (`app/utils/models.py`); `.env`
  `OPENAI_API_KEY` is only the dev fallback.
- Codex app-server: JSON-RPC over stdio, one container per code run, never a global install on the Mac
  ([docs/codex.md](../services/oce-svc/docs/codex.md)).
- `make oce` runs oce-svc on :8102 (`make oce-db oce-migrate` first).

## NON_AGENTIC (R39)
| | `TRUE` (default) | `FALSE` |
|---|---|---|
| work-svc | never calls oce-svc; agentic routes 403; no agent data in responses | calls oce-svc |
| oce-svc | every RPC/REST refused (`-32003` / 403); no OCE loop, no OCC call | on |
| frontend | `<Agentic>` hides buttons, Agents page, chat sidebar | shown |
| Cedar | `guards.cedar` forbids agentic actions | normal rules |

One value: root `.env` locally (`make agentic-on` / `make agentic-off`), ConfigMap `doublea-flags` on k8s.

## Code layout (R2 ≤ 500 lines, R3 lazy imports, R4 utils/)
```
services/oce-svc/
  app/main.py        app factory, lifespan, /healthz, routers
  app/config.py      settings      app/db.py   engine + session (schema oce)
  app/models/        agents, prompt_versions, skills, harness, runs, run_events, approvals, proposals, occ (R88)
  app/scheduler.py   queue, workers, slots, leases, recovery     app/seeds.py  default harness + skills, no agents (R89)
  app/features/      registry, runs, execute, proposals (R32), tools (bridge), platform_tools, context_tools
                     (R90: knowledge_search, graph_neighbors), web_tools, model_sync, mcp, stream, rpc,
                     notices, delivery (R92: messages to channels)
  app/control/       /v1 for other projects (R91): auth, namespaces, agents, catalog, runs, tasks, bootstrap;
                     channels, schedules, timer (R92)
  app/runners/       base.py (run context, control, the held timeout), oce.py (R88: OCC chat), approval.py,
                     codex.py, appserver.py (stdio client), repo.py (git),
                     safe_git.py (git in folders that an agent wrote), disk.py (SANDBOX_DISK)
  app/prompts/       assemble.py, enhancer.py, templates/*.md
  app/utils/         clients (work-svc, context-svc), redis, events, models (router), redaction,
                     occ (OCC client), occ_resources / occ_store / occ_ops / occ_sync (R90: one Agent per agent),
                     occ_agents / occ_deploy / occ_locks (slots, deploys, locks and leases),
                     openai_text (the prompt improver's direct OpenAI call)
  migrations/        Alembic (schema oce)
  manifests/         Kubernetes: base, data (Postgres, Redis), scale (R91)
  docs/              OCE-API.md (for other projects), api.md, runs.md, harness.md, prompts.md, oce.md, codex.md, data.md
  tests/
```

## Status
Built per [plan U5](../aidlc-docs/construction/plans/u5-oce-svc.md) and the
[model router add-on](../aidlc-docs/construction/plans/u5-model-router.md). OpenClaw removed by
[R88](../aidlc-docs/construction/plans/r88-openclaw-enterprise.md) step 1; OCE wired in step 3 (unit tests against a fake OCC; the live deploy stopped at OCE's
startup model check: no OpenAI credits). R90 ([plan](../aidlc-docs/construction/plans/r90-agents-in-oce.md)) made
every agent its own OCE Agent and fixed the 34 findings of the step-3 review
([r88-step3-review-findings.md](../aidlc-docs/construction/plans/r88-step3-review-findings.md)). A review of R90
itself found 30 more defects; all have a fix and a test
([r90-review-findings.md](../aidlc-docs/construction/plans/r90-review-findings.md), what is left: the plan's
"Review fixes (2026-12-17)"). Unit tests only (oce-svc 416, work-svc 304). Open: a real chat turn (no OpenAI
credits); the frontend does not send `create: true` for "+ New agent" yet.
End-to-end with a real OpenAI key and GitHub App: not run yet.
