# Data (R38)

Postgres schema **`oce`**, owned by role `oce` (`scripts/oce-db.sh`); oce-svc cannot read `work.*`. Tables come from
Alembic only (`make oce-migrate`, `make oce-migrate-new m="..."`). Newest revision: `a90c1e5d7b24` (R90: the three
new `agents` columns; `occ_agents` emptied and re-keyed by agent).

| Table | Rows |
|---|---|
| `agents` | key, name, description, kind (system\|custom), status (active\|disabled), harness_key, skills, prompt_version, can_propose_agents ("May design new agents", R32), and since R90: `workspace_id` (the agent's home workspace; null on a row saved before R90, filled by the reconcile), `model`, `effort` (the agent's own on OpenClaw Enterprise; null = the workspace default model / that model's default effort) |
| `prompt_versions` | agent_key + version (unique), profile JSON, rendered body, hash, created_by |
| `skills` | key, name, description, body, version |
| `harness_profiles` | see [harness.md](harness.md) |
| `runs` | id (= the run token's `run`), workspace, **number** (public "Run #12", unique per workspace, R79), agent, agent user, kind, status, trigger, input, rules, harness, runner (`oce`\|`codex`; runs finished before R88 keep `openclaw`), prompt version + hash, **model, effort** (R59), session key, Codex thread id, output, result, error, owner instance, timestamps |
| `run_counters` | workspace (key), last run number handed out; `runs.start` bumps it under the row lock |
| `run_events` | run_id + seq (unique), type, data (redacted; no deltas) |
| `approvals` | run, kind (command\|file_change), request, status, decision, decided_by |
| `agent_proposals` | workspace, run, proposed_by, key, name, description, profile, skills, harness, team_ids, status, decided_by |
| `occ_namespaces` | R88: per workspace what oce-svc made in OpenClaw Enterprise. `ws_key` (PK: the workspace uuid; an old `env` row from R88 is removed by the reconcile), OCC `namespace_id`, `credential_source_id`, `key_fp` (sha256 of key + base URL, 16 hex: tells a key change; never the key), updated_at |
| `occ_agents` | R90: one row per active DoubleA agent that has an Agent in OpenClaw Enterprise. id, `ws_key` (indexed), `agent_key` (= `agents.key` = the Agent's name in OCE), `model`, `effort` (what its Configuration holds; `''` = the model has no effort setting), `configuration_id`, `conf_fp`, `agent_id` (OCC, unique), `deployed_revision_id`, `deployed_fp`, `state` (stopped\|deploying\|running\|failed), `error` JSON `{code, message, detail}`, `deploy_requested_at` (when the last deploy was asked for, or when it failed), `last_used_at`; unique (ws_key, agent_key). State writes update a row by id and never insert, so a row that a sync removed is not made again. See [oce.md](oce.md#sync) |

### Control API (R91, [OCE-API.md](OCE-API.md))
| Table | Holds |
|---|---|
| `spaces` | namespaces: key, labels, limits, OpenAI and authz settings, their secrets encrypted. Its `id` is the `workspace_id` of the namespace's runs, agents and OCE Namespace |
| `api_clients` | who may call `/v1`: hash of the key, scopes, namespaces |
| `resources` | Codex plugins, service adapters, repositories, channels (R92): `kind`, `key`, `spec`, secret encrypted |
| `schedules` | R92: what an agent is asked at set times (`cron`, `every_s` or `at`), for which channels; `next_at` is the time that is due, `try_at` when to try it, `open_run` the run that goes on |
| `deliveries` | R92: one message to one channel: `type`, `data`, `status` pending, sent or failed, tries, reason. Kept for 30 days |
| `task_groups`, `tasks` | mode 2: the tasks with prerequisites, state, attempt, result |
| `audit_events` | every change and every decision of an authz-svc |
| `bootstrap_items` | what of the bootstrap file was applied (keyed hash) |

## Redis (`app/utils/redis.py`)
| Key | What |
|---|---|
| `oce:queue`, `oce:parked:<ws>`, `oce:parked:<ws>:<agent>`, `oce:parked-limits` | run queue (list); runs that wait for a place of their workspace or agent, so they do not block the others; the limit each of them waits for |
| `oce:run:<run>:stop`, `oce:run:<run>:late-end` | a stop that came before the run started; an end that must still be told |
| `oce:slots:ws:<ws>`, `oce:slots:agent:<ws>:<key>` | running counts (Lua take/give) |
| `oce:lease:<run>` | instance running it, 30 s |
| `oce:run:<run>:seq`, `oce:run:<run>:events` | event counter, live stream (1 hour after the end; then Postgres has the events without the text deltas) |
| `oce:run:<run>:control` | pub/sub: stop, pause, resume, message, approval |
| `oce:run:<run>:secrets` | the run token (TTL 30 min, deleted at the end) |
| `oce:mcp:<key>` | per-run MCP bridge key → run. Lives `timeout_s` + 3600 + 600 s and is renewed at every status change, because a wait for a person holds the timeout ([runs.md](runs.md#timeouts)); deleted when the run ends |
| `oce:settings-gen:<ws>` | the workspace's OpenAI settings generation; `models.sync` bumps it, so every oce-svc process reads the settings again (R88, [oce.md](oce.md#models)) |
| `oce:occ:lock:<ws>`, `oce:occ:dirty:<ws>`, `oce:occ:lock:slots` | R88: one OCE sync per workspace at a time, a sync asked for while one runs, slot changes. A lock (SET NX PX) holds its owner's token, is renewed while held and is released only by that owner (`utils/occ_locks.py`). `<ws>` is always a workspace uuid |
| `oce:occ:busy:<agent_id>` | R88: zset of runs in flight on an OCE Agent (lease → expiry); no stop or redeploy while it has members. A lease lives 90 s and its process renews it every 30 s, so a dead process's leases end by themselves |
| `oce:occ:seenlock:<agent_id>:<label>` | the first request to an OCC session without a mark, one run at a time (60 s, renewed while held; released when that request ends), so two runs at once send the history once |
| `oce:slot:<run>` | the run holds a concurrency slot (lives like the counters, renewed by the heartbeat). Whoever deletes it gives the slot back: the worker at the end, or `recover` for a lost run, so exactly once |
| `oce:occ:seen:<agent_id>:<label>` | R88: a time mark: when the last run that this OCC session holds was made (30 days). No mark → the history bootstrap; a mark → only later runs are sent. The label holds the person and the Agent revision ([oce.md](oce.md#history)) |

## Files
- `.data/oce-runs/<run>/`: a code run's workspace (repo, Codex home). Git-ignored.
- Left from OpenClaw (R88 step 1): `.data/openclaw/runtime/` and the Docker volume `doublea_openclaw` stay on disk
  (volumes are never deleted); nothing reads them.
