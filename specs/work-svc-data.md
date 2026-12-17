# work-svc data layer (R47–R52)

How work-svc stores, indexes, reads and caches work data at Linear scale; each thing is defined once (D15). Events:
[events-outbox.md](events-outbox.md). Boards: [board-list.md](board-list.md). Routes and models:
[work-svc-api.md](work-svc-api.md). Build plan: [u7-work-svc-data.md](../aidlc-docs/construction/plans/u7-work-svc-data.md).
The decision ids D1–D15 used in all four specs and the plan are defined in §0.

## 0. Decisions
Binding decisions of the lead architect for this unit (not reopened):

| Id | Decision |
|---|---|
| D1 | Event cursor = integer `sync_id`, gapless and monotonic: writes insert into `work.outbox` in their transaction; one leased sequencer moves committed rows into `work.activity_log` (the sequenced log, name and meaning kept) and assigns `sync_id`. Readers read only sequenced rows. No xid or string cursors |
| D2 | Issues order by `sort_key text COLLATE "C"` (fractional keys); tasks keep float `sort_order`; one move endpoint sets status + sort_key; rebalance is rare, batched in id order, one event |
| D3 | Issue numbers from `work.team_counters`, one `INSERT … ON CONFLICT … RETURNING n` statement in the write tx; `teams.issue_seq` retired; never ORM `get(with_for_update)` |
| D4 | Redis caches only reference metadata, under keys that embed `meta_version`s bumped in the write tx and read from rows loaded for authz; lists and boards are never cached; one key scheme (§7) |
| D5 | Lists: Cedar decides per distinct (team, project) shape with `issue.read`, batched, off the event loop when large, one pre-built `Entities`; predicates go to SQL; never per row |
| D6 | Realtime: one Redis subscriber per pod feeding an in-process hub; per-connection Cedar shape filter; card-sized frames (no description/body); detail views refetch; no per-connection pubsub |
| D7 | Idempotency: `work.request_idempotency`, row inserted first in the write tx; `Idempotency-Key` on POST/bulk |
| D8 | Background leadership by lease rows in Postgres (`work.leases`), never session advisory locks |
| D9 | `outbox` and `activity_log` partitioned by day; partitions pre-created (CREATE + ATTACH) by the leased maintenance job; retention drops partitions; one `include_name` regex |
| D10 | NON_AGENTIC=TRUE strips agent users and agent data from every new read model and frame through one helper, applied at the places listed in §8 |
| D11 | Notifications: observers keyed by event type in the relay, idempotent per (seq, subscriber); inbox by `activity_at DESC, id DESC`; unread grouping by `group_key`; preferences table; in-app only |
| D12 | Layout: `app/features/` (subpackages `relay/`, `notifications/`) + `app/utils/`; files ≤ 500 lines; lazy imports; new dependencies named and added to pyproject |
| D13 | Migrations: one linear chain of ≤ 6 revisions on the current head; `lock_timeout`; CIC in autocommit blocks; NOT VALID + VALIDATE; fixed naming convention |
| D14 | Partial-index predicates are SQL literals; hot queries verified with EXPLAIN (ANALYZE, BUFFERS) on the seed of §6.6 |
| D15 | One definition per thing: one IssueCard, one cursor format, one operationId per route, one name per index |

## 1. Targets
| What | Target |
|---|---|
| Size per workspace | 200 teams, 5k projects, 1M issues, 5M tasks, 20k users |
| Writes | 300/s peak across workspaces; several work-svc pods + 2 relay pods on AKS |
| Board first load | p95 < 150 ms server time for a team with 5k open issues (warm budget 15–25 ms) |
| List page (`query_issues`) | p95 < 100 ms inside one team, project or assignee; statement timeout 2 s |
| Realtime / inbox | commit → frame p95 < 500 ms; event → notification row p95 < 2 s |
| Board payload | ≤ 240 cards (default limits are the caps, [board-list.md §2](board-list.md#2-parameters)), ≤ 256 KB raw, ≤ 64 KB gzip; checked on the seed team in plan slice 8 |
| Measured | Cedar batch 70–75 µs per request (46 µs with pre-parsed entities, 125 µs single call); 300 cards validate 0.6 ms + serialize 0.6 ms (228 KB raw, 58 KB gzip); asyncpg pre-ping = 3 round trips per checkout |

## 2. Schema changes
All in schema `work`, ids stay UUIDv7, all through the U7 Alembic chain (§10).

### 2.1 New tables
| Table | Columns | Notes |
|---|---|---|
| `team_counters` | team_id PK → teams CASCADE, n bigint | issue numbers (§4); created and seeded in R1, one transaction |
| `project_stats` | project_id PK → projects CASCADE; issue_count, open_count, done_count, canceled_count int; estimate_total, estimate_done bigint; updated_at | non-archived issues only (§4) |
| `request_idempotency` | user_id, key varchar(100), request_hash bytea, status_code smallint, response jsonb, created_at; PK (user_id, key); BRIN (created_at) | D7, no FKs ([events-outbox.md §7](events-outbox.md#7-idempotency-d7)) |
| `notification_settings` | user_id, workspace_id, scope (`workspace`/`team`/`project`), scope_id, in_app bool, types text[], updated_at; PK (user_id, scope, scope_id) | D11; scope_id = workspace id for `workspace` |
| `outbox`, `activity_log` (rebuilt), `log_days`, `team_heads`, `leases`, `relay_dead_letters` | [events-outbox.md §2](events-outbox.md#2-tables) | D1, D8, D9 |

### 2.2 Changed tables
| Table | Change |
|---|---|
| `issues` | + `sort_key text COLLATE "C"` (NOT NULL after R4; replaces `sort_order`), + `closed_at`, + `version int DEFAULT 1`, + `task_count`, `task_done int DEFAULT 0`; − `sort_order` (R6); `fillfactor=85`, autovacuum vacuum/analyze scale factor 0.02 |
| `teams`, `workspaces` | both + `meta_version bigint DEFAULT 1`; teams + `archived_at`, − `issue_seq` (R6; R1 already seeded `team_counters.n` = greatest(issue_seq, max(number))) |
| `projects`, `iterations` | `projects` + `archived_at`; both + unique (id, team_id) for the composite FKs |
| `notifications` | + `group_key`, `reasons text[]`, `important bool`, `count int DEFAULT 1`, `actor_user_ids uuid[]`, `activity_at`, `last_event_seq bigint`; − FK on workspace_id (workspace purge deletes explicitly) |
| `views`; `attachments`, `artifacts` | `filters` JSON → jsonb, converted to `IssueWhere` (R2; the API calls it `where`, the column keeps the name `filters`; `order_by` holds the API's `sort`); `size` int → bigint (small tables today) |
| `labels`, `project_members`, `issue_relations` | unique label name per scope; one lead per project; `related` stored as (least, greatest) |

Not added: `issues.workspace_id` (lists filter `team_id = ANY(...)`), comment/attachment counters (cards do not show them).

### 2.3 Constraints, enums, names
NOT VALID skips only existing rows: Postgres checks the constraint on every later INSERT and UPDATE of any row. So a
CHECK is added only in the revision after which every row, and every running code path, satisfies it.

| Constraint | Rule | Added |
|---|---|---|
| `ck_issues_version`, `ck_issues_sort_key` | version ≥ 1 (new column, DEFAULT 1); `sort_key ~ '^[0-9A-Za-z]{1,64}$'` (new column, NULL passes) | R1 NOT VALID → VALIDATE R4 |
| `ck_issues_priority` | priority between 0 and 4 | R2 after clamping out-of-range rows → VALIDATE R4 |
| `ck_issues_status_times` | closed_at set ⇔ status in (Done, Canceled); completed_at ⇔ Done; canceled_at ⇔ Canceled | R2 after its backfill and fix-up pass → VALIDATE R4; code from plan slice 1b (and `seed.py`) already writes all three from `status` |
| `ck_issue_relations_not_self` | issue_id <> related_issue_id | R2 after the relation dedupe (self rows deleted) → VALIDATE R4 |
| `issues_project_id_team_id_fkey`, `issues_iteration_id_team_id_fkey` | (project_id, team_id) → projects (id, team_id) ON DELETE CASCADE; (iteration_id, team_id) → iterations (id, team_id) ON DELETE SET NULL (iteration_id) | R1 NOT VALID (FK triggers check only rows whose key columns change) → VALIDATE R4 |
| `ux_labels_name`, `ux_project_members_lead` | unique (workspace_id, team_id, lower(name)) NULLS NOT DISTINCT; unique (project_id) WHERE role = 'lead' | R2 dedupes, R3 builds (§10); code from slice 1b refuses new duplicates (409 / lead demotion under a row lock) |
| NOT NULL `issues.sort_key`, `notifications.group_key`, `notifications.activity_at` | validated CHECK (x IS NOT NULL) → SET NOT NULL (no scan) → drop the CHECK | R4 |

- No non-negative CHECKs on counters (a counter bug must not block writes; the nightly reconcile fixes drift). Enums
  unchanged: `work.status` (enum order = column order), priority 0–4 (0 = none), `relation_type`.
- Naming convention in `app/db.py` (new; today there is none and no CHECK exists). It avoids `ck_issues_ck_…`
  doubling because CHECKs are declared with short names: `ix: ix_%(column_0_label)s`, `uq:
  %(table_name)s_%(column_0_N_name)s_key`, `fk: %(table_name)s_%(column_0_N_name)s_fkey`, `pk: %(table_name)s_pkey`,
  `ck: ck_%(table_name)s_%(constraint_name)s`. The first four equal the names Postgres gave existing objects
  (autogenerate stays quiet).

## 3. Index plan
One name per index, declared once in the models' `__table_args__`, created by hand-written `CREATE INDEX CONCURRENTLY`
(R3); `tests/test_schema.py` compares `pg_indexes.indexdef` with `tests/schema_indexes.sql`. Partial predicates are
SQL literals (D14), repeated by every query meant to use them: `open` = `status IN ('Backlog','Ready','InProgress',
'Waiting','Hold')` (Hold: R85), `closed` = `status IN ('Done','Canceled')`, `live` = `archived_at IS NULL`.

| Index | Definition | Serves | Why partial / covering |
|---|---|---|---|
| `issues_team_id_number_key` | (team_id, number), keep | `KEY-n` lookup, `export_team_issues` keyset, team FK | |
| `ix_issues_team_open` | (team_id, status, sort_key, id) INCLUDE (estimate) WHERE live AND open | board open columns; open counts (index-only) | ~5k entries per team, not all history; INCLUDE feeds counts and estimate sums |
| `ix_issues_team_closed` | (team_id, status, closed_at DESC, id DESC) INCLUDE (estimate) WHERE live AND closed | closed columns and counts inside the window | close-time order; a window is one range scan |
| `ix_issues_project` | (project_id, status, sort_key, id) INCLUDE (estimate, archived_at, closed_at) | project board/list, project FK cascade, stats reconcile | full (FK); INCLUDE runs window and archived filters index-only |
| `ix_issues_iteration`, `ix_issues_milestone` | (iteration_id, status, sort_key, id) WHERE iteration_id IS NOT NULL; (milestone_id, status) WHERE milestone_id IS NOT NULL | iteration board and counts, milestone progress, FK SET NULL | most issues have neither |
| `ix_issues_assignee_open`, `ix_issues_assignee_closed` | (assignee_id, status, sort_key, id) INCLUDE (estimate) WHERE assignee_id IS NOT NULL AND live AND open; (assignee_id, status, closed_at DESC, id DESC) WHERE assignee_id IS NOT NULL AND live AND closed | my_assigned columns and closed window | skew-safe (seeded 100k-issue user) |
| `ix_issues_creator` | (creator_id, id DESC) WHERE live | my_created (uuid7 id = creation order) | |
| `ix_issues_title_trgm` | GIN (title gin_trgm_ops) WITH (fastupdate = off) | `q` (≥ 3 chars, with a scope) | no pending-list stalls |
| `ix_issue_labels_label` | issue_labels (label_id, issue_id) | label filters, label delete | PK (issue_id, label_id) serves the other way |
| `ix_work_issue_relations_issue_id`, `…_related_issue_id` | keep | relation counts, `blocked` filter, `touched_team_ids` lookup | |
| `ix_tasks_issue`, `ix_tasks_assignee` | tasks (issue_id, sort_order, id); tasks (assignee_id, status) WHERE assignee_id IS NOT NULL | task lists, count reconcile; my tasks | first replaces `ix_work_tasks_issue_id`; R79's `tasks_issue_id_number_key`, `ix_work_tasks_identifier` stay |
| `ix_comments_issue` / `ix_comments_parent` | (issue_id, created_at, id) / (parent_id) WHERE parent_id IS NOT NULL | comment keyset / thread FK | replaces `ix_work_comments_issue_id` |
| `ix_notifications_inbox`, `ix_notifications_unread` | (user_id, workspace_id, activity_at DESC, id DESC) WHERE archived_at IS NULL; (user_id, workspace_id) WHERE read_at IS NULL AND archived_at IS NULL | inbox keyset; unread count (index-only) | archived rows are never listed |
| `ux_notifications_open_group` | UNIQUE (user_id, group_key) WHERE read_at IS NULL AND archived_at IS NULL | grouping upsert | one open group per (user, issue) |
| `ix_notifications_issue`, `…_project` | (issue_id) / (project_id) WHERE … IS NOT NULL | FK cascades | |
| `ix_issue_subscriptions_user` | (user_id, issue_id) | my_subscribed | PK serves by issue |
| `ix_notification_settings_scope` | (scope_id, scope) INCLUDE (user_id, types) | observers: who opted in to a team/project | |
| outbox / activity_log | [events-outbox.md §2](events-outbox.md#2-tables) | | |

- Dropped in R6: `ix_work_issues_team_id`, `_status`, `_project_id`, `_iteration_id`, `_assignee_id`, `_identifier` (`KEY-n`
  uses teams.key + number), `ix_work_tasks_issue_id`, `ix_work_comments_issue_id`, `ix_work_notifications_user_id`.
- No index on `updated_at` or `priority` (bounded top-N sorts inside one scope, §6.4; each extra key column makes more
  updates non-HOT: watch `n_tup_hot_upd / n_tup_upd`). Users are never hard-deleted: no full assignee/creator FK index.

## 4. Counters
| Counter | Kept correct by |
|---|---|
| issue number (`team_counters.n`) | one statement, late in `create_issue` (D3): `INSERT INTO work.team_counters (team_id, n) VALUES (:t, 1) ON CONFLICT (team_id) DO UPDATE SET n = team_counters.n + 1 RETURNING n`. Never ORM `get(with_for_update)`: without `populate_existing` it returns the stale identity-map value. Every existing team has its row from R1 (seeded in the same transaction that creates the table), and `create_team` inserts the row for a new team, so `VALUES (:t, 1)` only ever applies to a brand-new team |
| `issues.task_count`, `task_done`, `task_seq` | task writes lock the parent issue (`FOR NO KEY UPDATE`) and update them in the same tx (`task_seq` numbers new tasks, R79); they emit `issue.updated` |
| `project_stats` | `counters.apply(deltas)`: deltas from (before, after) of every issue row the tx changed (create, delete, status, project, estimate, archive/restore, bulk, move, iteration close); one `INSERT … ON CONFLICT DO UPDATE SET x = project_stats.x + EXCLUDED.x` in project_id order |
| `teams/workspaces.meta_version` | `UPDATE … SET meta_version = meta_version + 1` in the write tx (§7) |

- `app/utils/counters.py` is the only writer (a CI check lists the modules allowed to write `issues`, `tasks`,
  counters). Test: 500 random operations (bulk, move, iteration close, member removal), then `verify() == []`.
- `counters.reconcile(project_ids | issue_ids)` is exact while writes run. Per project, one short transaction:
  `INSERT INTO project_stats (project_id) VALUES (:p) ON CONFLICT DO NOTHING`, `SELECT … FOR UPDATE` on that row,
  then a new statement recounts the project's issues and overwrites (`SET x = :recounted`, never `+`). A writer that
  already applied its delta holds the row lock, so the recount (READ COMMITTED, fresh snapshot after the lock) sees its
  commit; a writer that has not yet reached `project_stats` waits and adds its delta on top of a recount that did
  not include it. Task counts: the same with the parent issue locked `FOR NO KEY UPDATE`. R2 and the nightly
  reconcile (relay `maintenance`, 5k-row chunks, metric on drift) both use it.
- From plan slice 1b the deltas create `project_stats` rows with partial counts; nothing reads them until slice 1c has
  run `counters.reconcile` over every project and issue (after R2–R4), and only then do reads switch to them.
- Lock order in every write tx: `request_idempotency` → issues (id asc) → tasks (id asc) → `team_counters` →
  `project_stats` (project_id asc) → teams/workspaces (meta_version) → outbox insert. Hot rows come last, so their
  locks live only until COMMIT (zone-redundant HA adds ~1–2 ms to each commit).

## 5. Sort keys (D2)
- `issues.sort_key`: fractional base-62 key, `COLLATE "C"` (byte order `0-9 < A-Z < a-z`), soft max 48, CHECK ≤ 64.
  Open columns order by `(sort_key, id)` inside (team, status); closed columns by `(closed_at DESC, id DESC)`.
- `app/utils/rank.py` (vendored, no dependency): `between(a, b)`, `n_between(a, b, n)`, `jittered(a, b)` (random
  suffix, so two concurrent moves into one gap rarely collide; equal keys still order by `id`), `place(...)`.
- Clients never send keys. `move_issues` is the one endpoint that positions issues and sets status with it
  ([board-list.md §8](board-list.md#8-moves-status--sort_key)). Create: top of its column, or after `after_id`.
  PATCH or bulk status change into an open status: top of the new column (`n_between(None, first_key, n)`).
- Column lock: every write that computes keys from a column's current keys (create, PATCH/bulk into an open status,
  `move_issues`) and `rank.rebalance` first take `pg_advisory_xact_lock(hashtextextended('rank:' || team_id || ':' ||
  status, 0))`, one per (team, status) in sorted order, before reading neighbour keys. Transaction-scoped, so D8 allows
  it; a rebalance can no longer commit new keys between a move's neighbour read and its write.
- Rebalance (rare), owned by the relay `maintenance` role only: it scans `activity_log` after its own offset for
  `changes.sort_key` longer than 48 chars and rebalances that (team, status) at most once a minute (throttle state in
  memory; a restart only rebalances early). A nightly pass takes columns whose longest key is > 32. One tx: column
  lock, rows locked in id order (deadlock-safe with bulk), UPDATE in chunks of 500 with evenly spaced keys in current
  order, then one event `team.reranked {status}`; clients refetch that column.
- Backfill (R2): per (team, status) in today's `sort_order, id` order, with an encoder frozen in the migration.
- Tasks, projects, milestones and favorites keep float `sort_order` (not on cards; cards show only task counts):
  the server appends max + 1, `move_task` writes the midpoint. Their conversion is deferred.
- context-svc: the ontology drops the issue `sort_order` property and does not add `sort_key` (ordering is a UI
  concern; `team.reranked` reaches it as a `noop` stub, so a graph `sort_key` would go stale).

## 6. Read path (R48)
### 6.1 Rules
- Every list is one set-based query plus one query per related kind; no SQL inside loops; no implicit lazy loads
  (`Issue.labels`, `Project.milestones` become `lazy="raise_on_sql"`). Writes are set-based too (`UPDATE … FROM
  unnest(:ids, :vals)`, `INSERT … SELECT unnest(…)`, `ON CONFLICT` upserts).
- Per-request DataLoader (`app/utils/loader.py`) in `db.info["loaders"]`: `await loaders.many(kind, ids)` runs one
  `= ANY(:ids)` query per kind and memoizes it for the request (users, label_ids, relation counts, teams, projects,
  iterations, milestones, cards). Only `many()`; single loads call it with one id.

### 6.2 Keyset pagination and the cursor
- One format (`app/utils/keyset.py`): `base64url(JSON [1, qh, k1, …, id])`; `qh` = first 8 bytes (hex) of sha256 of
  the normalized query (scope, where, sort, group, column); `k*` = the last row's values in the declared order.
  Malformed or `qh` mismatch → 400 "cursor does not match this query".
- Row comparison `(a, b, id) > (:a, :b, :id)` when all directions agree, else the expanded OR form. Sort values
  never NULL in the key (sentinels, §6.4). No OFFSET anywhere.

### 6.3 Cedar on lists (D5)
- `app/middleware/scopes.py: readable(db, p, action, shapes) -> set[Shape]`, `Shape = (team_id, project_id | None)`.
  Cedar decides each shape on a synthetic `Issue` with that team/project as attributes and parents: `issue.read` for
  reads, `issue.update` for bulk and moves, never `team.read` as a stand-in. SQL then gets `team_id =
  ANY(:full_teams) OR (team_id, project_id) IN (:pairs)`; never a per-row check.
- `shape_safe` (startup) fails if an `Issue` policy reads attributes other than team/project, or an `Artifact` policy
  reads attributes other than team/project/visibility, and records per action whether a policy reads the project.
  Not project-dependent (today's `issue.read`): one shape per team. Dependent (`issue.update`, via project leads):
  the (team, project) pairs of the candidate rows (bulk: locked rows; boards: the team's projects).
- Cost: one pre-built `Entities` per request (`from_json_str(…, release_gil=True)`), chunks of ≤ 200 requests
  (~10 ms); above 200, `asyncio.to_thread` with `await asyncio.sleep(0)` between chunks (the batch call keeps the GIL).
- In-process LRU (10k, 60 s) keyed by (user, membership hash, policy hash, action, scope, meta versions); membership
  events clear the user's entries. Checks: `test_cedar_invariants.py`, a shape-equivalence test (shape decision =
  per-row decision on seeded rows), a CI timeit guard on 200 shapes (≈ 9–15 ms cold).

### 6.4 Filters and sorts compiled to SQL
- `IssueWhere` ([work-svc-api.md §4](work-svc-api.md#4-filter-and-sort-issuewhere)) compiles in `app/utils/filters.py`
  to SQLAlchemy with bind params, except statuses, `archived_at IS NULL` and other partial-index predicates, which
  are literals. The readable-shape predicate is ANDed outside the user's tree.
- Sort expressions (one per `IssueSortField`): manual `sort_key`; priority `CASE priority WHEN 0 THEN 5 ELSE priority
  END`; status the enum order (`status`); created `id`; updated `updated_at`; title `lower(title)`; due_date
  `coalesce(due_date, <sentinel>)`; estimate `coalesce(estimate, <sentinel>)`; completed_at `coalesce(completed_at,
  <sentinel>)`; `id` last. `nulls` picks the sentinel: `last` (default) → `'infinity'` for dates, `2^31` for estimate;
  `first` → `'-infinity'`, `-1`. Keyset values are therefore never NULL.
- Plan classes, chosen by the compiler:

| Class | When | Plan |
|---|---|---|
| A | manual / closed order in a status column of one team, project, iteration or assignee | index range + LIMIT (keyset) |
| A′ | the same orders across several teams (views, multi-team boards) | `unnest(:teams) CROSS JOIN LATERAL (… ORDER BY sort_key, id LIMIT n)`, merged on the same key: exact keyset |
| B | any other sort inside a narrowed scope of ≤ 20,000 rows (team, project, iteration, assignee, creator, subscribed, label) | top-N sort; a `LIMIT 20001` probe on the narrowing index decides |
| — | anything else | 422 "add a team, project or assignee filter" |

- Dynamic groups (assignee, priority, project, label, iteration, milestone): one query with `row_number() / count() /
  sum() OVER (PARTITION BY g)` over the scope's open issues plus the closed window, `SET LOCAL work_mem = '32MB'`;
  `closed_window=all` is refused there. The workspace-wide warm list is retired (`export_team_issues` pages one team).
- NON_AGENTIC=TRUE: the assignee group key and every `assignee_id` predicate compile on `CASE WHEN assignee_id =
  ANY(:agent_ids) THEN NULL ELSE assignee_id END` (agent ids from one loader query), so agent-assigned issues group
  and filter as unassigned, matching how cards show them (§8). Creator likewise.
- `q`: `title ILIKE '%' || :q || '%' ESCAPE '\'` with `%`, `_`, `\` escaped; ≥ 3 chars; always ANDed with a scope
  (trigram index). A `KEY-n` value resolves by (teams.key, number) first. Full text stays in context-svc search.

### 6.5 Algorithms that replace nested loops (`app/utils/algo.py`)
`group_by` / `index_by` dicts to attach children (O(n)); `build_tree` for comment threads (one pass); `bfs_levels`
with `deque` and a visited set for blocks chains on reads (depth ≤ 50); `heapq.merge` for sorted streams; set algebra
for recipients and readable sets. The blocks-cycle check on writes is one recursive CTE under
`pg_advisory_xact_lock(hashtextextended('blocks:'‖ws, 0))`.

### 6.6 Snapshots and query plans (D14)
- `app/utils/snapshot.read_snapshot(db)`: COMMIT the request's implicit tx (never rollback: it expires ORM objects),
  then `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY`, `SET LOCAL statement_timeout = '2s'`, `SET LOCAL
  plan_cache_mode = force_custom_plan` (literal predicates keep partial indexes usable by generic plans elsewhere).
  Board and list builders run inside it, including the authz loads of team/workspace rows, so `meta_version` and the
  event watermark match the data. `pool_pre_ping=False`, `pool_recycle=300`, one retry of a read on a dropped connection.
- Plan checks (`tests/perf/test_plans.py`): each hot builder runs 6× through asyncpg, then `EXPLAIN (GENERIC_PLAN)`
  and `EXPLAIN (ANALYZE, BUFFERS)`; asserts the index name, no Seq Scan on issues / notifications / activity_log, and
  equal buffers for page 1 and page 500. Seed: 1 workspace, 200 teams, 5k projects, 1M issues (one team with 5k
  open + 100k closed, one assignee with 100k), 5M tasks, 20k users, 2M notifications, 10M activity rows over 30 day
  partitions; `VACUUM ANALYZE` first.

## 7. Redis cache (D4)
The one key scheme (hash tag per workspace, cluster-safe):

| Key | Holds | Version |
|---|---|---|
| `dx:{ws:<ws_id>}:meta:ws:<wv>` | workspace labels, teams (id, key, name, color, archived), workspace settings | `workspaces.meta_version` |
| `dx:{ws:<ws_id>}:meta:team:<team_id>:<tv>:<wv>:<yyyymmdd>` | team settings, members (≤ 1,000, briefs), team + workspace labels, projects (live, ≤ 500), their milestones, iterations with `starts_at`/`ends_at`/`completed_at` (not completed, or ended in the last 90 days) | `teams.meta_version` + workspace version + UTC date (the 90-day iteration set rolls daily without a write) |

- Iteration state is never cached: `current` / `upcoming` / `past` are computed at read time from the cached dates, so a
  iteration boundary needs no write and no new key.
- Bumped in the write tx: team ← its labels, projects, milestones, iterations, team/project members, settings;
  workspace ← workspace labels, members, teams, user profile changes (which also bump every team of the user).
- Read: versions come from the team/workspace rows loaded for authz inside the snapshot → `MGET` (one slot) → miss:
  build in the same snapshot, `SET NX EX 21600`. Exact: the bump commits with the change, a reader that sees version
  v builds from data that includes v, old keys are never read again; read-your-writes holds whatever the relay lag.
- Values: pydantic-core JSON bytes, zstd (stdlib `compression.zstd`) above 8 KB, 1-byte codec prefix, < 100 KB; over
  a cap → `truncated` and pickers page `list_members` / `list_team_projects` (20k members are never one value).
- Not cached: issue lists, boards, cards, counts (indexes serve them), principals (2 SQL per request; deferred).
  Redis down: circuit breaker (3 errors → open 30 s) → straight to the DB, no user-visible error.

## 8. NON_AGENTIC (D10)
One helper module, `app/utils/flags.py`. It exists today with `agentic_enabled()` (the router dependency of agents,
agentic, agent_runs and settings): keep it, and extend the module with:
- `agentic() -> bool` = `not doublea_common.non_agentic()` (the one source of the flag; `settings().non_agentic`
  calls the same function);
- `agent_ids(db) -> frozenset[uuid]` (one loader query on `users.kind = 'agent'`, memoized per request / relay batch);
- `strip_agents(obj, agent_ids)`: user-id fields that hold an agent id → null, agent users removed from user lists;
- `agentic_event(ev, agent_ids) -> bool`: true when `entity == 'artifact'`; or `changes` has the key `agent`; or
  entity ∈ {member, team_member, project_member, project} and the subject user (`entity_id`, `changes.member` or
  `changes.user_id`) is an agent; or entity == `comment` and the actor is an agent.

With `NON_AGENTIC=TRUE` it runs at:

| Where | Effect |
|---|---|
| `features/refdata.py` meta builders, `list_members`, `list_team_members`, `list_project_members`, pickers, search proxy | agent users removed |
| `list_issue_subscribers` (`IssueSubscribers.user_ids`) | agent ids removed |
| card and issue builders (`app/utils/cards.py`) | agent assignee or creator → null (shown unassigned; `IssueCard.creator_id` is `uuid \| None`) |
| `utils/filters.py` and the dynamic-group path | agent assignee/creator compiled as NULL (§6.4), so group_by=assignee has no agent column and `assignee_id {null: true}` matches agent-assigned issues |
| task builders; comment lists and frames | `agent_id`, `source` → null; comments by agents hidden |
| relation views (`RelationView`, `RelationOut`) | agent `creator_id` → null |
| `features/history.py` | agent actor → null; events where `agentic_event` is true hidden |
| notification list, unread count and `notification` frames | agent ids removed from `actor_user_ids` / `actor_user_id`; groups whose only actors are agents hidden and not counted |
| realtime hub encoder, catch-up, `/workspaces/{ws}/sync` | events where `agentic_event` is true dropped (sequence gaps are fine for clients: they dedupe by `sync_id ≤ last`); agent ids in `actor`, `changes`, `before` and `data` (assignee_id, creator_id, user_id, …) → null |
| notify registry | agentic observers not registered; agents are never recipients |

context-svc pushes are internal and unchanged. One NON_AGENTIC=TRUE test per new endpoint, for frames, for
group_by=assignee and `assignee_id {null: true}` with an agent-assigned issue, and for a notification group caused
only by an agent (plan slice 3e).

## 9. Azure
- Postgres Flexible Server, same major as compose (18); nothing here needs more than 16 (`EXPLAIN (GENERIC_PLAN)` 16,
  NULLS NOT DISTINCT and SET NULL column lists 15, DETACH CONCURRENTLY 14). `outbox.id` uses a sequence default, not
  an identity column, because identity on partitioned tables needs 17 ([events-outbox.md §2](events-outbox.md#2-tables)).
- App pods use the built-in PgBouncer on 6432 (transaction mode, `pgbouncer.max_prepared_statements` > 0 for asyncpg);
  relay and migrations use the direct port 5432 (CIC, DETACH CONCURRENTLY, long polls). Only transaction-scoped
  settings and locks (`SET LOCAL`, `pg_advisory_xact_lock`); no session advisory locks (D8). App and relay roles run
  with `timezone = 'UTC'` (role setting).
- `azure.extensions`: `pg_trgm`, `vector`. `idle_in_transaction_session_timeout = 10s`, app role `statement_timeout =
  5s`. Failover: leases expire in 15 s, clients retry with Idempotency-Key. activity_log ≈ 0.5 KB per event.
- Redis: Azure Managed Redis (TLS 10000, OSS cluster policy) preferred, Azure Cache for Redis (TLS 6380) works.
  `REDIS_URL=rediss://…` with the access key from a Kubernetes Secret, 200 ms timeouts (Entra token auth for Redis
  is deferred: it needs a refreshing credential provider and a new dependency, see the plan). Every per-workspace key
  and channel carries `{ws:<id>}`; the control channels `relay:wake` and `rt:{ctl}` are global (one slot each).
  Realtime uses SPUBLISH/SSUBSCRIBE (Redis ≥ 7). `maxmemory-policy volatile-lru` (all keys TTL).

## 10. Migrations (D13)
One linear chain on the current single head (today `8e4d2b6a1c90` public ids, R79; the U4 `project_repositories`
revision may land first, so run `alembic heads` before writing), at most 6 revisions:

| Rev | Content |
|---|---|
| R1 `u7_expand` | naming convention, `pg_trgm`, §2.1–2.2 columns and tables (not the event tables), unique (id, team_id), composite FKs NOT VALID, the R1 CHECKs of §2.3 NOT VALID, views.filters jsonb, sizes bigint. In the same transaction: `INSERT INTO work.team_counters SELECT t.id, greatest(t.issue_seq, coalesce(max(i.number), 0)) FROM work.teams t LEFT JOIN work.issues i ON i.team_id = t.id GROUP BY t.id` |
| R2 `u7_backfill` | batched (below): sort_key, closed_at, status times (fix-up of rows whose times do not match status), priority clamp, notification merge + group_key + activity_at, label/lead/relation dedupe (self relations deleted), views v1 → v2; then `counters.reconcile` for project_stats and task counts (overwrite, §4); then the R2 CHECKs of §2.3 NOT VALID |
| R3 `u7_indexes` | §3 indexes CONCURRENTLY in `op.get_context().autocommit_block()`; INVALID leftovers dropped first; the three unique indexes run as a loop: merge duplicates → CIC → if INVALID, drop, merge again, retry (3×) |
| R4 `u7_validate` | VALIDATE CHECKs and FKs; SET NOT NULL via validated CHECK |
| R5 `u7_events` | outbox, partitioned activity_log, legacy attach, first partitions, log_days, team_heads, leases (seeded), relay_dead_letters ([events-outbox.md §9](events-outbox.md#9-partitions-d9)) |
| R6 `u7_contract` | drop `issue_seq`, `sort_order`, replaced indexes, old FKs; only after no code reads them |

- `env.py`: `transaction_per_migration=True`; each revision starts with `SET LOCAL lock_timeout = '3s'`, retried 5× on
  lock timeout; `ALEMBIC_DATABASE_URL` = direct port, never PgBouncer; `include_name` skips partition children with
  one regex `^(outbox|activity_log)_p(\d{8}|legacy)$`.
- R2 never runs as one transaction: each pass runs inside `op.get_context().autocommit_block()`, sets the session
  `SET lock_timeout = '3s'` once, then an explicit `BEGIN … COMMIT` per 5k-id range. Every batch is idempotent
  (`WHERE sort_key IS NULL`, `WHERE group_key IS NULL`, …), so a re-run continues where it stopped.
- R2's merges and dedupes write rows without events; plan slice 1c runs context-svc `graph.rebuild` afterwards.
- Rehearsed on the perf seed while pgbench runs reads; the max lock wait is recorded in the plan.
