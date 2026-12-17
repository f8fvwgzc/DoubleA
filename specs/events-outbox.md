# Events: outbox, sequencer and relay (R50, R51, R27)

Every write stores its events in `work.outbox` in the same transaction (R50). One leased **sequencer** moves
committed outbox rows into `work.activity_log` and gives each the next `sync_id`: an integer, gapless and
monotonic (D1). Every reader (SSE/WS frames and catch-up, `/sync`, context-svc pushes and `sync.events`, history, the
board watermark) reads only sequenced rows, so it never sees a gap that fills later and never sees an outbox id.
Relay roles read the log after their own offset. Redis is only a transport: losing it loses no event. Decisions D1–D15:
[work-svc-data.md §0](work-svc-data.md#0-decisions). Data rules: [work-svc-data.md](work-svc-data.md); board use:
[board-list.md §7](board-list.md#7-watermark-etag-and-deltas).

## 1. Flow
```
request tx : request_idempotency → domain rows → events.emit(...) → outbox rows → COMMIT → PUBLISH relay:wake
sequencer  : outbox (committed, by id) → activity_log (id = sync_id) + log_days + team_heads, DELETE moved rows  [one tx]
realtime   : activity_log after its offset → SPUBLISH rt:{ws:<id>} → per-pod hub → SSE / WebSocket
notify     : activity_log after its offset → notifications rows → frames to recipients
context    : activity_log after its offset → context-svc graph.ingest (context-svc also pulls sync.events)
maintenance: own offset for on-demand rebalances; partitions, retention, purges, reconcile
scheduler  : no offset (reserved)
```

## 2. Tables
### `work.outbox`: the queue (partitioned by day on `created_at`, D9)
| Column | Type | Notes |
|---|---|---|
| id | bigint DEFAULT nextval('work.outbox_id_seq') | sequence with CACHE 1 (an identity column on a partitioned table needs PG 17); insert order; PK (id, created_at) |
| created_at | timestamptz DEFAULT now() | partition key (writer's transaction time) |
| event_id | uuid (uuid7) | stable id end to end (frames, board `pending`) |
| workspace_id, type | uuid, text | type = `<entity>.<action>`; no FKs on this table |
| entity_type, entity_id, action, actor_user_id | text, uuid, text, uuid | as today's activity rows |
| team_id, project_id, issue_id, related_issue_id | uuid NULL | scope: routing, Cedar shape, history |
| touched_team_ids | uuid[] NULL | other teams whose boards the event changes (§3); the sequencer bumps their `team_heads` |
| visibility | text NULL | artifact events only: the artifact's visibility, for the `artifact.read` shape (§6.1) |
| recipient_user_id | uuid NULL | private event (favorites, own notification state, private views) |
| changes, before | jsonb | §3 |
| version, request_id, quiet, schema_version | int, uuid, bool, smallint | entity version after the write; groups one request's events; `quiet` = no notifications; schema_version = 1 |

Indexes per partition: PK and `ix_outbox_ws (workspace_id, id)` (board pending set). No `data` column: readers
load current state (§5.3). Autovacuum on partitions: scale factor 0, threshold 5,000, cost delay 0.

### `work.activity_log`: the sequenced log (partitioned by day on `created_at`, D9)
Same columns and types as the outbox, plus `id bigint` = **sync_id** (set by the sequencer, no default), `created_at`
= sequencing time (partition key; PK (id, created_at)) and `occurred_at` = the writer's time (envelope `at`). It keeps
its name and meaning (D1) and is the history source (R47) for `activity_retention_days` (default 400).
Indexes: `ix_activity_ws (workspace_id, id)` catch-up and `/sync`; `ix_activity_issue (issue_id, id) WHERE issue_id
IS NOT NULL` and `ix_activity_related (related_issue_id, id) WHERE related_issue_id IS NOT NULL` history;
`ix_activity_entity (entity_id, id)` redrive check and non-issue history.

### Small relay tables
| Table | Columns | Use |
|---|---|---|
| `log_days` | day date PK, first_seq, last_seq | cursor → first partition: `created_at >= (SELECT min(day)::timestamp AT TIME ZONE 'UTC' FROM work.log_days WHERE last_seq > :since)` prunes partitions in any session time zone |
| `team_heads` | team_id PK, seq | last sync_id that touched the team (board ETag) |
| `leases` | name PK, owner, epoch bigint, expires_at, last_seq, paused, needs_reset, updated_at | §8 |
| `relay_dead_letters` | role, seq, entity_type, entity_id, error, attempts, first_failed_at, last_failed_at, status (dead / redriven / discarded); PK (role, seq) | §6.2 |

Only the relay writes them; `log_days` and `team_heads` in the sequencer's transaction.

## 3. Writing events
`app/events.py` is the only writer of `outbox`:
```python
events.emit(db, p, *, ws_id, entity, entity_id, action, changes=None, before=None, team_id=None, project_id=None,
            issue_id=None, related_issue_id=None, recipient=None, quiet=False, version=None, visibility=None)
await events.commit(db)   # flush → one multi-row INSERT into outbox → COMMIT → best-effort PUBLISH relay:wake
```
- `actor_user_id = getattr(p, "user_id", None)` (None for system writers such as `repositories.status`; the agent
  principal in `agent_rpc`). `request_id` comes from `db.info["request_id"]`, set by the request dependency (one
  uuid7 per request; the relay and scripts set their own).
- `events.commit` publishes only `relay:wake` (no payload) and returns nothing: no outbox id ever leaves the process,
  because only the sequencer's `sync_id` is a cursor. There is no inline frame publish and no inline
  `context_sync.push` (both come from the relay roles, §6).
- Every write route ends in `events.commit`, never `db.commit` (exemptions: plan §9). One request's events share
  `request_id`.
- **Lock first**: the aggregate root is loaded `FOR NO KEY UPDATE` with `populate_existing` before `before` is
  computed: `access.issue(lock=True)` in PATCH, DELETE, move, archive, task, comment and relation writes (relations
  lock both issues in id order); bulk locks all ids in id order. So one aggregate's events get outbox ids, and
  then seqs, in commit order.
- `changes` = new values of the changed fields. It keeps today's keys that context-svc reads (`user_id`, `member`,
  `role`, `sync_requested`; `project_linked` / `project_unlinked` once U4 R76 lands `project_repositories`; work-svc
  does not emit them today). Labels: the full `label_ids` plus `added`/`removed`.
- `before` = old values of the changed fields, i.e. the state before **this** event (not before `data`). Issue
  events always add team_id, project_id, iteration_id, milestone_id, assignee_id, creator_id, status, priority,
  closed_at, archived_at (enough to move board counts and check the old shape). Deletes store the key fields of the
  deleted row (relation: issue_id, related_issue_id, type).
- Long text: only issue/task `description` edits keep the text in `changes`/`before` (history shows the diff). Frames and
  catch-up replace it with `description_changed: true`. Comment bodies are never stored in events.
- Mentions: `utils/mentions.py` runs inside the write transaction, where the old and new text are both in hand.
  `comment.created` / `comment.updated` and issue/task description edits carry `changes.mention_ids_added: [uuid]`
  (ids only, no text; on create every mention is new). The mention observer reads only this field.
- `touched_team_ids`: relation events hold both issues' teams. Issue events that change open/closed, archived or
  deleted state add the teams of the issues this issue blocks (one query on `ix_work_issue_relations_issue_id`
  inside `events.emit`, before a delete cascades the relations away), because their `blocked_by_count` changes.
- Archive/restore are `updated` with `changes.archived_at`; counter-only changes are `issue.updated` with
  `task_count`/`task_done` (context-svc compatible).
- Fan-out is bounded: bulk ≤ 500 ids; deleting a referenced entity (label, milestone, iteration) emits one
  `<entity>.deleted` that clients and context-svc apply by id (FKs clear the references); iteration close emits one
  event per moved issue.

## 4. Sequencer (D1)
Runs in the relay under lease `sequencer`, one transaction per batch of ≤ 500 rows:
1. `SELECT … FROM outbox ORDER BY id LIMIT 500`: committed rows only; a lower id still in flight is taken later.
2. Fence and reserve: `UPDATE leases SET last_seq = last_seq + :n WHERE name = 'sequencer' AND owner = :me AND
   epoch = :e AND expires_at > now() RETURNING last_seq - :n` → `base`. No row → the lease is lost → ROLLBACK.
3. `INSERT INTO activity_log` with `id = base + row_number() OVER (ORDER BY outbox.id)`, `created_at = now()`.
4. Upsert `log_days` (`day = (now() AT TIME ZONE 'UTC')::date`) and `team_heads` (max seq per team over `team_id`,
   the old team in `before.team_id`, and every id in `touched_team_ids`).
5. `DELETE` the moved outbox rows by (id, created_at); COMMIT.

- Gapless: seq grows by exactly the rows moved, inside one fenced transaction. Monotonic: one owner; a zombie's
  step 2 matches no row. Readers see a whole batch or none of it.
- Wake: writers `PUBLISH relay:wake` after commit (best effort). Idle polling every 100 ms (10 ms while busy) with
  `SELECT id FROM outbox ORDER BY id LIMIT 1` (index probe, never a heap EXISTS). Ceiling ≈ 500 rows per 5–10 ms.
- `sync.head` = the sequencer's `last_seq`. R5 seeds it with the legacy `max(id)`, so stored client cursors stay valid.

## 5. Envelope
### 5.1 Fields (exact names)
| Field | Log column | Realtime frame | context-svc envelope |
|---|---|---|---|
| `sync_id` int | id | yes | yes (`int(sync_id)`, gap test) |
| `event_id` uuid | event_id | yes | yes (additive) |
| `ws` uuid | workspace_id | no (connection's ws) | yes |
| `entity`, `id`, `action` | entity_type, entity_id, action | yes | yes |
| `actor` uuid or null | actor_user_id | yes | yes |
| `at` ISO time | occurred_at | yes | yes |
| `changes` | changes | yes (long text stripped) | yes |
| `before` | before | yes (long text stripped) | yes (additive) |
| `data` | not stored | card-sized current state or null (§5.3) | today's full `*Out`, current state |
| `lost` bool | — | true when the reader may not see the entity's current state: remove it; `lost` ⇒ `data: null` | — |
| scope ids, `touched_team_ids`, `visibility`, `recipient`, `quiet`, `version`, `request_id` | columns | routing and filters only | — |

### 5.2 Frames
```json
{"type":"sync","sync_id":42,"event_id":"0193…","entity":"issue","id":"…","action":"updated","actor":"…","at":"…",
 "changes":{"status":"Done"},"before":{"status":"Ready","team_id":"0193a…","project_id":"0193b…"},"data":{"…":"IssueCard"},"lost":false}
{"type":"notification","data":{"…":"NotificationOut"},"unread":12}
{"type":"ready","sync_id":42}    {"type":"reset","sync_id":42}    {"type":"resync","sync_id":42}
```
- `reset` and `resync` carry the head `sync_id`, as today's `reset` does (`connection.ts` saves it; without it every
  reconnect would end in `reset` again). Today's `transport.ts` drops unknown frame types, so the server sends
  `reset` instead of `resync` until the frontend adds `resync` (plan coordination row, prerequisite of slice 7c).
- `GET /workspaces/{ws}/sync?since=` keeps today's response model `SyncPage {events, last_sync_id, reset}`; `events`
  are the same frames as the stream.
- New fields (`event_id`, `before`, `lost`) are additive; the frame `data` shape changes only in the slices that
  name a frontend prerequisite (§5.3).
- Applier rules (frontend session): skip `sync_id ≤ last` (and the board watermark); apply `data` only if
  `data.version ≥ cached.version`; `data: null` on `updated` → ignore (a later frame follows); `deleted` or `lost` →
  remove; `description_changed` → refetch the detail. Board counts follow the per-issue rule of
  [board-list.md §7](board-list.md#7-watermark-etag-and-deltas) (never "subtract from `before`, add to `data`").
  Relation frames, and issue frames with `touched_team_ids`, carry the affected cards in `data.cards` (≤ 50, only
  the cards the connection may read; more → `data.cards_truncated: true` and the client refetches those boards'
  counts) so blocked counts update.

### 5.3 `data` is current state, loaded in batch
- Readers load the current rows of a batch's entities with one query per kind (`app/features/relay/hydrate.py`, the
  same loaders as `sync.export`). Hydrate also returns each entity's **current shape**: (team_id, project_id) of the
  issue; for tasks, comments, relations and attachments, of the parent issue; for artifacts, plus visibility.
- Realtime and catch-up get card projections, all defined once in
  [work-svc-api.md §3](work-svc-api.md#3-models): `IssueCard`, `TaskCard`, `CommentCard` (no description, no body).
  Issue frames from slice 2b until slice 7d send `IssueOut` without `description` (plus `description_changed`),
  which needs the frontend applier to merge fields instead of replacing the object (prerequisite of 2b); slice 7d
  switches them to `IssueCard`.
- context-svc gets today's canonical `*Out` (IssueOut with embedded labels, raw RelationOut, RepositoryOut; plus
  `project_ids` once U4 R76 lands `project_repositories`). On `deleted` events context `data` stays `null` as today,
  so a relation delete stays the exact `UnlinkId('relation:<id>')` (context-svc's delete branch ignores `@link`
  `when`); `before` is sent as an additive field. An earlier event whose row is already gone goes as a `noop` stub
  (its `deleted` follows).
- Frames for deleted rows: `data: null`. Current state is never older than the event, so applying frames in seq
  order converges and `version` stops regressions.

## 6. Consumers
### 6.1 realtime (D6)
- Publisher role: reads ≤ 500 log rows after its offset, hydrates cards and current shapes, `SPUBLISH rt:{ws:<id>}`
  once per event (one payload with scope, event shapes, current shape and data), then advances its offset (CAS).
  Lag > 1,000 → jump to head and publish `resync` (or `reset`, §5.2) on `rt:{ctl}`.
- Per pod: one hub (`features/realtime.py`) with one subscriber connection per Redis shard; channels ref-counted by
  local connections. No per-connection pubsub. Notification frames travel on the same `rt:{ws:<id>}` channel with a
  `recipient`; the hub delivers them only to that user's connections.
- Shape checks: `issue.read` for issue, task, comment, relation and attachment events; `team.read`, `project.read`
  for team and project events; artifact events `artifact.read` on a synthetic Artifact (team, project, visibility),
  shape key (team, project, visibility); other workspace-level events need only the connection's `workspace.read`;
  private events go only to their recipient.
- Per event and connection: `data` is sent only if the connection can read the event's after-shape **and** the
  entity's current shape. Readable event shape (after or `before`) but not the current one → `lost: true, data: null`
  (example: an issue edited in team A, then moved to team C before hydration, reaches a reader of A only as `lost`,
  never with its card from C). Neither → nothing. `data.cards` entries are checked per card the same way.
- Shape cache: per (user, membership hash), shared by that user's connections on the pod. Unknown shapes are
  resolved in batches: the hub collects the distinct users waiting on unknown shapes for one event batch and calls
  `scopes.readable` once (one pre-built `Entities`, `asyncio.to_thread` above 200 requests, D5); frames of that batch
  wait for it. Cleared on the user's membership events and on policy reload.
- Encode once: NON_AGENTIC strip ([work-svc-data.md §8](work-svc-data.md#8-non_agentic-d10), `flags.agentic_event`
  and `strip_agents`) and JSON bytes per (event, variant), shared by all connections; queue of 1,000 frames per
  connection, overflow → `reset`.
- Catch-up (`since`): single-flight per (pod, ws) from the lowest waiting cursor: `workspace_id = :ws AND id >
  :since AND created_at >= floor` (§2), at most 24 h and 2,000 events, else `reset`; hydrated and filtered like live
  frames (current-shape rule included); then `ready`. `GET /workspaces/{ws}/sync?since=` returns the same frames as
  a `SyncPage`. Heartbeat every 15 s.

### 6.2 notify (D11, R51)
- Observer pattern: `features/notifications/registry.py` maps event types to `Subscriber`s (protocol: `types:
  set[str]`, `async def candidates(events, ctx) -> list[Candidate]`). Runs in the relay role `notify` (its own lease
  and offset).
- Observers: assigned/unassigned; mentions (reads only `changes.mention_ids_added`, §3); comment on a subscribed
  issue; reply to my comment; status change of a subscribed issue; priority raised to Urgent (important); blocked by
  an issue; new issue in an opted-in team/project (`notification_settings`); project status/health to its members.
  Agentic observers only when agentic. Never the actor, an agent or a non-member.
- Per batch: candidates → recipients in ≤ 10 queries (subscriptions, settings, memberships, user kinds) → Cedar
  `issue.read` per (user, shape) outside the write tx → one write tx: upsert on `ux_notifications_open_group`
  (duplicates merged in Python first; `DO UPDATE … WHERE notifications.last_event_seq < EXCLUDED.last_event_seq`)
  and the offset CAS → COMMIT → `notification` frames with `unread` to each recipient. Re-running a batch adds nothing.
- Grouping: `group_key = 'issue:<id>'` (else `'n:<id>'`); an open (unread, not archived) group adds count, reasons
  and actors and moves `activity_at`; after a read the next event opens a new group. Inbox order `activity_at DESC,
  id DESC`. The user's read/archive goes through the outbox as private events (other tabs update).
- Not in the global log: rows are the durable record; after a reconnect the client refetches inbox page 1 and the
  unread count. Read or archived rows older than 180 days are purged (maintenance).
- Poison event: 5 failures → `relay_dead_letters`, advance, alert. Redrive only if no later seq of the same issue
  was processed, else `discarded`.
- Cedar: `entity Notification in [Workspace] = { owner: User }`, `notification.read` / `notification.update`, an
  owner permit and a guard forbid unless owner (admins too) — [work-svc-api.md §8](work-svc-api.md#8-cedar-changes).
- Migration without a window of duplicates or 500s:
  1. Slice 1b: today's inline insert writes `group_key = 'n:<notification id>'` (always unique) and `activity_at`.
  2. R2 merges open duplicates per (user, issue) (keep the newest, sum count, union actors) and sets
     `group_key = 'issue:<id>'` on open issue rows; new rows keep arriving as `'n:<id>'`, so no new duplicate appears.
  3. R3 builds `ux_notifications_open_group` CONCURRENTLY (merge → CIC → if INVALID drop, merge, retry).
  4. Slice 1c, deployed after R3: the inline insert becomes `INSERT … ON CONFLICT (user_id, group_key) WHERE read_at
     IS NULL AND archived_at IS NULL DO UPDATE` with `'issue:<id>'`. Slice 6a replaces it with the `notify` role.
  A migration test seeds two unread rows per pair and inserts during R2/R3.

### 6.3 context (R27)
- Role `context` pushes every seq in order, unfiltered, exactly as today: `graph.ingest({"events": [...]})`. Private
  and system events (`team.reranked`) go as stubs `{sync_id, ws, entity: "noop", id, action: "noop"}`, so seqs stay
  contiguous and context-svc's gap test stays exact.
- Retries with backoff; after 60 s of failures it jumps to head: correctness comes from context-svc pulling
  `sync.events` (its 30 s loop). No dead letters and no out-of-order redrive for context.
- `sync.events(since, limit ≤ 500)` → `{"events": [...], "head": n}`, hydrated per kind (no per-row snapshot).
  `sync.head` = sequencer head. `sync.export` pages each kind with batch loaders and keeps its sync_id-0 `upsert`
  rows (context-svc rebuild depends on them). Retired: `context_sync.upsert` (agentic accept_tasks, sync_id 0) and
  `changes.tasks_added`; agent task batches go through `bulk_create_tasks` and emit events.
- `head` in `graph.ingest`: context-svc's JSON-RPC rejects unknown params, so work-svc sends it only when the setting
  `CONTEXT_INGEST_HEAD` is on (default off) after context-svc ships the parameter.
- Graph side (context-svc session): the optional `head` param, `_seq` guards on nodes and edges, tombstones, `noop`
  stubs; the ontology drops `sort_order` and does not add `sort_key` ([work-svc-data.md §5](work-svc-data.md#5-sort-keys-d2)).

### 6.4 cache, maintenance, scheduler
- cache: no consumer. Metadata keys carry DB versions ([work-svc-data.md §7](work-svc-data.md#7-redis-cache-d4)).
- maintenance: partitions (hourly), retention (daily), idempotency purge (every 10 min, 5k rows per loop), counter
  reconcile (nightly), rank rebalance (on demand from its own log offset, at most once a minute per column, and
  nightly; [work-svc-data.md §5](work-svc-data.md#5-sort-keys-d2)), notification purge, dead-letter alerts.
- scheduler: reserved for iteration rollover and auto-archive of closed issues (deferred).

## 7. Idempotency (D7)
- `Idempotency-Key` header (≤ 100 chars): optional on every mutating POST, required on `bulk_*` routes.
- `app/utils/idempotency.py`, at the start of the write tx: `INSERT INTO request_idempotency … ON CONFLICT DO NOTHING
  RETURNING 1`. A concurrent duplicate blocks here on the unique index, before any counter or row lock.
- Conflict → read the row: same `request_hash` (sha256 of method, route template, path params, canonical JSON body)
  → replay status and body with `Idempotent-Replayed: true`; another hash → 422.
- Before `events.commit` the handler stores status_code and response; only 2xx are kept (errors roll the row back,
  so a retry runs again). Rows older than 24 h are purged by `maintenance`.

## 8. Leases (D8)
| Role | Offset | Work |
|---|---|---|
| sequencer | `last_seq` = head | §4 |
| realtime, notify, context | own `last_seq` | §6.1, §6.2, §6.3 |
| maintenance | own `last_seq` (rebalance scan only) | §6.4 |
| scheduler | — | §6.4 |

- Acquire: `UPDATE leases SET owner = :me, epoch = epoch + 1, expires_at = now() + interval '15 s' WHERE name = :n
  AND expires_at < now() RETURNING epoch`. Renew every 5 s without changing the epoch: `SET expires_at = now() +
  interval '15 s' WHERE name = :n AND owner = :me AND epoch = :e` (no row → lease lost, stop at once). Every role
  write carries `owner = :me AND epoch = :e` (fencing). Database clock only. No session advisory locks (PgBouncer
  transaction mode).
- `paused` stops a role; `needs_reset` makes a consumer jump to head.
- Deployment `work-relay` (2 replicas, `python -m app.features.relay`); in dev `RELAY_MODE=inline` runs every role
  inside the work-svc process.

## 9. Partitions (D9)
- `outbox` and `activity_log` are range-partitioned by UTC day on `created_at`: `outbox_pYYYYMMDD`,
  `activity_log_pYYYYMMDD`. The pre-U7 table becomes `activity_log_plegacy` (FROM MINVALUE to the cutover day).
- One helper, `app/utils/partitions.py: ensure(db, parent, first_day, days)`: `CREATE TABLE … (LIKE parent INCLUDING
  DEFAULTS INCLUDING CONSTRAINTS)`, a CHECK on the bounds, then `ALTER TABLE parent ATTACH PARTITION … FOR VALUES …`
  under `SET lock_timeout = '2s'` with retries. Never `CREATE TABLE … PARTITION OF` on the hot path, never a DEFAULT
  partition. R5 calls it for today through today + 7 (so writes work before the relay first runs); `maintenance`
  keeps 7 days ahead (alert below 2 spare days); the test DB fixture calls the same helper.
- Retention: outbox partitions ≥ 2 days old and empty → `DETACH PARTITION … CONCURRENTLY` (autocommit) + DROP; an old
  non-empty one alerts (sequencer stuck). activity_log partitions older than `activity_retention_days` and below
  every role's offset → the same.
- Legacy attach (R5, work-svc stopped; no production yet), in this order:
  1. `ALTER TABLE work.activity_log RENAME TO activity_log_plegacy`; `ALTER TABLE work.activity_log_plegacy RENAME
     CONSTRAINT activity_log_pkey TO activity_log_plegacy_id_key` (frees the name for the new parent).
  2. `ALTER COLUMN entity_type TYPE text, ALTER COLUMN action TYPE text` (binary-coercible, no rewrite); `changes`
     json → jsonb (a rewrite; acceptable with work-svc stopped).
  3. Drop the identity on `id` and the FKs (`activity_log_workspace_id_fkey`, `activity_log_actor_user_id_fkey`, and
     the `actor_agent_id` FK and column if still present).
  4. Add the parent's other columns (`occurred_at` = `created_at`, scope columns, `event_id` = generated uuid7, …).
     Backfill `issue_id`: `entity_id` for `entity_type = 'issue'`; for task, comment, attachment and relation rows by
     joining to the current rows (`tasks.issue_id`, …). Rows whose entity no longer exists keep `issue_id` NULL and do
     not appear in issue history. Pre-U7 rows have no `before`.
  5. Build `UNIQUE (id, created_at)` and the parent's other indexes CONCURRENTLY with matching definitions (the old
     `ix_activity_ws_id (workspace_id, id)` is attached as the partition of `ix_activity_ws`), then drop
     `activity_log_plegacy_id_key`.
  6. Validated CHECK `created_at < cutover`, then ATTACH without a scan.
  7. Seeds: every lease's `last_seq` = legacy `max(id)`; one `log_days` row `(day = (min(created_at) AT TIME ZONE
     'UTC')::date, first_seq = min(id), last_seq = max(id))`, so a legacy cursor prunes to the legacy partition and on.
- Alembic `include_name` skips children with one regex: `^(outbox|activity_log)_p(\d{8}|legacy)$`.

## 10. Failure scenarios
| Failure | What happens | What users see |
|---|---|---|
| Redis down | writes commit; the publisher retries; meta cache falls back to the DB | no live updates ("Reconnecting"); correct data after reconnect |
| Relay down | outbox grows, head stops; alert when the oldest outbox row is > 30 s old | own writes visible (read-your-writes from the DB), others' on reload; notifications late |
| Sequencer zombie | its fence matches no row; its batch rolls back | nothing |
| context-svc down | pushes retry, then context-svc pulls when back | search and agent context stale for a while |
| Poison event in notify | dead letter, advance, alert | that notification missing until redrive |
| Postgres failover | in-flight transactions fail; leases expire in 15 s | one retry; Idempotency-Key makes it exactly-once |
| No outbox partition for today | inserts fail | writes return 500; prevented by R5's first 8 days, 7 days ahead + alert at < 2 |
| Long transaction holds xmin | outbox dead tuples slow the sequencer | slower live updates; alert at transaction age > 60 s |
| Client offline > 24 h or > 2,000 events behind | `reset` | full refetch (skeleton for a moment) |
| Realtime lag > 1,000 | jump to head + `resync` (`reset` until the frontend knows `resync`) | "Syncing", then hubs catch up from the log |
| Slow client | its queue passes 1,000 frames | `reset` for that client only |
