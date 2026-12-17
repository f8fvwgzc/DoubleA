# U7 — work-svc data layer: outbox, read path, board, Linear API (R47–R52)

Design: [work-svc-data.md](../../../specs/work-svc-data.md), [events-outbox.md](../../../specs/events-outbox.md),
[board-list.md](../../../specs/board-list.md), [work-svc-api.md](../../../specs/work-svc-api.md). Written 2026-12-17 from
five area designs, two reviews (integration, scale-skeptic) and the binding decisions D1–D15 (defined in
[work-svc-data.md §0](../../../specs/work-svc-data.md#0-decisions)).

- **Numbering:** this unit is U7 ([u6-rag-impact.md](u6-rag-impact.md) is U6). The Alembic revision slugs are
  `u7_expand`, `u7_backfill`, `u7_indexes`, `u7_validate`, `u7_events`, `u7_contract`.
- **Rules:** build in this order. Each slice is small, ships with its tests, keeps `make check`, `make test` and
  `make test-work` green, updates the spec it touches, and runs `make openapi` when routes change. Python files ≤ 500
  lines, lazy imports, features in `app/features/` (subpackages only `relay/` and `notifications/`), helpers in
  `app/utils/`.
- **New dependencies: none** (stdlib `compression.zstd`, pydantic-core JSON, vendored `rank.py`; Redis uses the
  access key). k6 is a global tool: ask the user before installing it.

## Before slice 1 (orchestrator)
- [x] `requirements.md`: under R47–R52 record (a) NON_AGENTIC=TRUE shows agent-assigned issues as unassigned (D10),
      (b) history is kept `activity_retention_days` = 400, then dropped (ask the user; archive is deferred) — recorded; 400 days confirmed by the user 2026-12-17
- [x] `index.md` links the four new specs; `data-model.md`, `api.md` (Realtime → events-outbox.md), `work-svc.md`
      (layout, `events.commit` rule), `architecture.md` (relay), `frontend.md` (boards replace the workspace list),
      `feature-flags.md` (D10 points) link to them instead of repeating them
- [x] `aidlc-state.md`: U7 = this plan (after U6 RAG); one line in `audit.md`
- [ ] Hand-offs below agreed; `alembic heads` shows one head (today `9d3f6a1b2c47`, R84 iteration time zone; cycles are now iterations)
- [ ] Makefile: `make test-work` (work-svc tests that need Postgres, `make infra-up` first, like `test-graph`);
      `make check` runs it when the database is reachable

## 1. Migrations (D13)
- [ ] 1a `env.py` + `db.py`: naming convention, `transaction_per_migration`, `SET LOCAL lock_timeout = '3s'` + 5
      retries, `ALEMBIC_DATABASE_URL` (direct port), partition regex in `include_name`. No schema change; test:
      autogenerate is empty.
- [ ] 1b R1 `u7_expand` (seeds `team_counters` in the same transaction; only the R1 CHECKs of work-svc-data.md §2.3)
      + code that fills the new columns while reads stay as today: `utils/counters.py` (`issue_number` per D3, fixes
      the `issue_seq` race; `create_team` inserts its counter row; task counts; `project_stats` deltas),
      `utils/rank.py` (sort_key on create and PATCH, column lock), `version`; every issue write and `seed.py` set
      `closed_at` / `completed_at` / `canceled_at` from `status`; today's inline notification insert writes
      `group_key = 'n:<notification id>'` and `activity_at`; `create_label` returns 409 on a duplicate name (checked
      under `pg_advisory_xact_lock` on the name); `set_project_member` locks the project row and demotes the old lead.
- [ ] 1c R2 `u7_backfill` (autocommit block, `BEGIN … COMMIT` per 5k ids, idempotent batches; then the R2 CHECKs
      NOT VALID) + R3 `u7_indexes` (CIC; merge → CIC → retry loop for the unique indexes) + R4 `u7_validate`; then
      `counters.reconcile` over every project and issue; then context-svc `graph.rebuild` (R2 merged and deduped rows
      without events); only then reads switch to sort_key, closed_at and project_stats. Same deploy, after R3: the
      inline notification insert becomes the `ON CONFLICT … DO UPDATE` upsert with `'issue:<id>'`
      ([events-outbox.md §6.2](../../../specs/events-outbox.md#62-notify-d11-r51)). Tests: two unread notifications
      for one (user, issue) merge, with inserts running during R2/R3; label/lead dedupe; an old Done issue can be
      PATCHed between R1 and R2; first `create_issue` after R1 in an existing team gets max + 1; 500 random
      operations then `counters.verify() == []`; reconcile during concurrent writes stays exact;
      `pg_indexes.indexdef` snapshot.

## 2. Outbox, sequencer, hub (D1, D6, D8, D9)
From slice 2a on, every frame and every context-svc push comes from sequenced `activity_log` rows: no outbox id is
ever used as a `sync_id`.
- [ ] 2a R5 `u7_events` (legacy attach as in events-outbox.md §9, first 8 days of partitions via
      `utils/partitions.py`); `events.emit(db, p, …)` / `events.commit(db)` write the outbox and publish only
      `relay:wake`: the inline frame publish and `context_sync.push` are deleted in the same change; `request_id` in
      `db.info`; lock-first loaders (`access.issue(lock=True)`, `populate_existing`); `features/relay/` with leases,
      the sequencer (`log_days`, `team_heads` incl. `touched_team_ids`) and two minimal roles: `realtime` (today's
      frame shape, PUBLISH on today's `ws:<id>` channel, today's per-connection subscribers unchanged) and `context`
      (`graph.ingest` as today). `RELAY_MODE=inline` for `make work`. Until 2b, `queue_note` keeps publishing
      notification frames on `user:<id>` after commit, and today's subscriber keeps listening there.
- [ ] 2b per-pod hub (one subscriber per Redis shard, ref-counted channels, encode once, bounded queues) replaces
      the per-connection subscribers in the same change that switches the `realtime` role to SPUBLISH on
      `rt:{ws:<id>}`; per-connection shape cache (batched Cedar per (user, membership hash)), the current-shape rule
      and `lost` frames, NON_AGENTIC strip (`flags.agentic_event`); `queue_note` sends notification frames on
      `rt:{ws:<id>}` with a `recipient` until 6a. Frames are card-sized from here: `TaskCard`, `CommentCard`, issue
      frames = `IssueOut` without `description` + `description_changed`. Prerequisite: the frontend applier merges
      fields instead of replacing objects. Roles `maintenance` (partitions 7 days ahead, retention, purges);
      `work-relay` manifest written but parked with `k8s/`.
- [ ] 2c `sync.events` / `sync.head` / `sync.export` read the log with batch hydration (no per-row snapshot);
      `sync.export` keeps its sync_id-0 `upsert` rows; retire `context_sync.upsert` (agentic accept_tasks, sync_id
      0) and `changes.tasks_added`; `head` in `graph.ingest` only behind `CONTEXT_INGEST_HEAD` (default off).
- [ ] Tests: `test_outbox_order` (T1 holds its transaction 2 s while T2 commits: no stall, no skip, no reader sees a
      gap); every frame and context push carries a sequenced `sync_id` > the legacy max; a zombie sequencer is fenced;
      2×50 concurrent PATCHes on one issue (last `before` and hydrated data equal the row); partition attach/detach
      while inserts run; 2 pods × 200 connections hold one Redis subscription per pod per shard; a user without the
      team gets nothing; edit in team A, move to C, deliver to a reader of A only → `lost`, no card.

## 3. Read path (R48, D5, D14)
- [ ] 3a `utils/loader.py` (`many()` only), `raise_on_sql` on Issue.labels / Project.milestones,
      `utils/snapshot.py`, `pool_pre_ping=False`, `utils/algo.py`.
- [ ] 3b `middleware/scopes.py` (shapes, pre-parsed entities, chunks, `to_thread`, LRU), `shape_safe` startup guard
      (Issue and Artifact policies), `test_cedar_invariants.py`, shape-equivalence test, CI timeit guard (200 shapes).
- [ ] 3c `utils/keyset.py`, `schemas/query.py` (`IssueWhere`, `IssueCard`, `TaskCard`, `CommentCard`, `GroupCount`,
      `IssueSortField`, `GroupBy`, `ClosedWindow`, pages), `utils/filters.py` (literals, plan classes, null
      sentinels), `features/issue_query.py` (`query_issues` with counts in a savepoint, `export_team_issues`).
- [ ] 3d `utils/cache.py` + `features/refdata.py` (`get_team_meta`, `get_workspace_meta`; iteration state computed at
      read time); meta_version bumps in every write of work-svc-data.md §7; Redis `rediss://` + access key; cache
      tests with Redis on and off.
- [ ] 3e extend `utils/flags.py` (keep `agentic_enabled`) with `agentic()` (wraps `doublea_common.non_agentic()`),
      `agent_ids()`, `strip_agents()`, `agentic_event()`; wire it into every row of work-svc-data.md §8 (member,
      team-member, project-member and subscriber lists, cards, tasks, comments, relation views, history,
      notifications, filters and dynamic groups). NON_AGENTIC=TRUE tests: one per endpoint, group_by=assignee and
      `assignee_id {null: true}` with an agent-assigned issue, an agent-only notification group, agent `member.updated`
      frames dropped.

## 4. Board (R52)
- [ ] 4a `features/board.py`: `get_board`, `get_board_page`, `get_board_counts` for the team scope, watermark, ETag
      (window `since` included) / 304, card-referenced meta.
- [ ] 4b scopes project, iteration, my_assigned, my_created, my_subscribed, view; `query_board`; dynamic `group_by`
      (24 groups with cards).
- [ ] 4c `move_issues` (column advisory lock) + `rank.rebalance` (one tx, id order, `team.reranked`) run by the
      `maintenance` role from its log offset (≤ once a minute per column) and nightly.
- [ ] Tests: snapshot + replay of concurrent writes gives exact counts (incl. two events of one issue hydrated
      together); 304 path, and no 304 after the window moved; a blocker in team B closes → team A's ETag changes;
      concurrent moves and a rebalance keep a total order; multi-team drag changes status only.

## 5. API slices (R47); each: routes, Cedar, events, tests, spec, `make openapi`
- [ ] 5a `utils/idempotency.py` (D7, required on bulk); operationId = function name + `tests/operation_ids.txt`
      (assertion over `app.openapi()["paths"]`); `/rpc` out of the schema (`libs/common` owner); Cedar schema change
      of work-svc-api.md §8 (`label.create` moved, not added twice)
- [ ] 5b issues: get by `KEY-n` → IssueDetail; PATCH with added/removed labels and project moves; archive / restore;
      delete removes favorites; `list_issue_history`
- [ ] 5c bulk: `bulk_update_issues`, `bulk_archive_issues`, `bulk_restore_issues`
- [ ] 5d relations (kinds, normalization, blocks-cycle CTE, target `issue.read`, `touched_team_ids`), subscriptions,
      comments (edit, delete, Comment entity, `utils/mentions.py` in the write tx → `mention_ids_added`)
- [ ] 5e tasks: issue-count events, `bulk_create_tasks` (agentic `accept_tasks` moves to it), `move_task`,
      `query_tasks`, `bulk_update_tasks`
- [ ] 5f labels, milestones, iterations (`pg_advisory_xact_lock`, overlap, complete), projects (archive, members, one
      lead), teams (archive, leave), workspace members (remove, paging; remove refuses agent users with 409, as
      invites do: an agent's memberships come only from the agents routes, specs/auth.md "Agents")
- [ ] 5g views (`IssueWhere`, PATCH, View entity), favorites (Favorite entity, private events, update)
- [ ] 5h remove `search_issues`; remove `list_workspace_issues` once the frontend uses boards

## 6. Notifications (R51, D11)
- [ ] 6a `features/notifications/`: registry + `Subscriber` protocol + observers (mentions read only
      `mention_ids_added`); relay role `notify` replaces `queue_note`; upsert with the seq guard; `notification`
      frames with `unread`
- [ ] 6b inbox routes (keyset on activity_at, unread count, read / archive as private events, settings); Cedar
      Notification entity, synthetic inbox resource and owner guard
- [ ] 6c dead letters + redrive rule; retention purge
- [ ] Tests: grouping and regrouping after read; replaying a batch adds nothing; team opt-in; actor and agents never
      notified; admin denied; NON_AGENTIC observers off; a mention added by an edit notifies once, an unchanged one
      not again

## 7. Realtime catch-up and cards (D6)
- [ ] 7c catch-up single-flight per (pod, ws), 24 h / 2,000-event limits, current-shape rule; lag jump + `resync`
      (`reset` until the frontend knows `resync`)
- [ ] 7d issue frames switch to IssueCard once the frontend applier renders labels from `label_ids` (frontend session)
- [ ] Tests: a reconnect gets the missed events with data; a lagging hub gets `resync`

(7a/7b moved into slice 2b.)

## 8. Perf seed + EXPLAIN checks (D14)
- [ ] `tests/perf/seed.py` (`make perf-seed`, database `doublea_perf`): the seed of work-svc-data.md §6.6, then
      `VACUUM ANALYZE`
- [ ] `tests/perf/test_plans.py`: every hot builder 6× through asyncpg, `EXPLAIN (GENERIC_PLAN)` and
      `EXPLAIN (ANALYZE, BUFFERS)`; index names, no Seq Scan, page 1 vs page 500 buffers; board budget and payload
      (≤ 240 cards, ≤ 256 KB raw, ≤ 64 KB gzip) on the 5k-open / 100k-closed team; the 100k-issue assignee
- [ ] Migration rehearsal on the seed while pgbench runs reads; record the max lock wait here: ____

## 9. Tests and contract
- [ ] One DB fixture (`tests/conftest.py`, database `work_test_<pid>`, partitions via `utils/partitions.ensure`),
      run by `make test-work`; one perf seed, one plan-test module
- [ ] NON_AGENTIC=TRUE test per new endpoint and for frames
- [ ] Concurrency: bulk vs single PATCH without deadlock; counters verified after 500 random operations (bulk, move,
      iteration close, member removal)
- [ ] CI: only allowed modules write issues / tasks / counters; every write route ends in `events.commit`, except
      routes with no workspace event: `admin.py`, `session.py`, `entra_login.py`, `console_gate.py` (removed in R88),
      `middleware/providers.py` (user upserts) and the `agents.py` routes that write no workspace data
- [ ] R6 `u7_contract` once no code reads `issue_seq`, `sort_order` or the replaced indexes
- [ ] Specs, `aidlc-state.md`, `audit.md` updated

## Deferred
| Item | Why |
|---|---|
| `sort_key` for tasks, projects, milestones, favorites | D2 allows float; none of them is on a card |
| Email / push notifications | D11: in-app channel first |
| Principal (membership) cache in Redis | 2 SQL per request is cheap; add only with measurements |
| Iteration rollover, auto-archive of closed issues | need team settings and product rules; the `scheduler` role is ready |
| Archiving activity_log partitions before retention drops them | retention default needs the user's answer first |
| `issue_history` table for very old issues | only if history p95 > 50 ms on the seed |
| Read replicas for lists | lists need read-your-writes; revisit with load data |
| `If-Match` / optimistic concurrency | `version` is in place; no client asks for it yet |
| Comment and attachment counts on cards | the UI shows neither |
| Workspace-wide sorts outside plan classes A / A′ / B | no index can serve them at 1M issues; 422 asks for a filter |
| k6 load and SSE soak tests | global tool, needs the user's OK; EXPLAIN checks cover plans meanwhile |
| 3-shard Redis cluster in compose | infra; hash tags and SPUBLISH are unit-tested on key slots |
| Entra (token) auth for Redis | tokens expire hourly; needs a refreshing credential provider and a new dependency (`redis-entraid`, which pulls `azure-identity`), named and added to pyproject then |
| Live (zero-downtime) R5 legacy attach | no production yet; R5 runs with work-svc stopped |
| Graph-side redrive guards, `head` param, tombstones, edge `_seq`, `noop` stubs, ontology drops `sort_order` | context-svc session owns them |
| Board UI, applier rules, If-None-Match, IndexedDB watermark, label rendering from ids | frontend session owns them |
| Edits to existing specs and AI-DLC files | not allowed in the design step; first checklist above |

## Coordination with in-flight sessions
| Session | What | When |
|---|---|---|
| context-svc | It lands its current ingest change first. Then: accept the optional `head` param (work-svc turns `CONTEXT_INGEST_HEAD` on after); `noop` stubs advance `last` only; `_seq` guards on nodes and edges, tombstones; reject a batch whose head ≤ last applied; `event_id`, `before` are additive fields; `team.reranked` and `<entity>.deleted` aggregates; ontology drops `sort_order` (no `sort_key`); delete branch keeps `UnlinkId` while `data` is null (apply `@link` `when` before work-svc would ever send `before` as `data`) | before slice 2c; `graph.rebuild` available for slice 1c |
| frontend (realtime) | Applier merges fields instead of replacing objects | before slice 2b |
| frontend (realtime) | `resync` in `transport.ts` TYPES and handled; `reset`/`resync` save `sync_id`; `lost` ⇒ remove; relation `data.cards` | before slice 7c |
| frontend (API) | Breaking changes land with the slice, with `npm run api:sync`: 5b `get_issue` path param `issue_id` → `issue_ref`, IssueDetail; 5f `list_members`, `list_workspace_projects` list → page (`api/queries/workspace.ts`); 5d `list_comments` list → CommentPage; 5g `update_view` PUT → PATCH; 6b `mark_read` → `mark_notification_read`, `archive` → `archive_notification` (204 → NotificationOut), `read_all` → `read_all_notifications` (→ {count}) (`api/mutations/inbox.ts` `markRead` / `readAll`), `list_notifications` → NotificationPage (and `lib/realtime/apply.ts` `setQueryData<Notification[]>` on notification frames) | same slice as each change |
| frontend (boards) | Boards and lists on `get_board` / `query_issues` (board-list.md §9, query keys under `["ws", ws]`); version guard and per-issue count records; resume cursor persisted with the cache; Idempotency-Key per mutate; mentions as `[@Name](mention:user/<uuid>)`; labels from `label_ids` | from slice 4; 7d needs it first |
| work-svc owners of `events.py`, `utils/context_sync.py`, `features/sync.py` | this unit owns them from slice 2 | slice 2 |
| U6 RAG unit (active) | Undo reads `activity_log.before` (from R5) instead of today's rows; the "all tasks of issue Done → oce-svc `plans.extend`" hook becomes a relay observer in `features/notifications/registry.py` or a relay role, never an inline post-commit call | before its Undo / plans step |
| U4 GitHub repos add-on | its `project_repositories` revision may land first: chain on the head at build time. Its `sync.py` / `agent_rpc.py` / `project_ids` / repository event changes land before slice 2, or are rebased onto `events.emit` and `relay/hydrate.py` | slice 1 / slice 2 |
| libs/common owner | `include_in_schema=False` for `/rpc` routes | slice 5a |
| infra (parked k8s) | `work-relay` Deployment, Azure server params (`timezone = 'UTC'` on app and relay roles), Redis TLS / cluster policy / access-key Secret | before deploy |
