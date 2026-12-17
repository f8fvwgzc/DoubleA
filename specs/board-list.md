# Board and list views (R52)

One request returns a scope's columns, counts and the metadata the returned cards reference; after that only
deltas arrive. Grouped list views (sections) use the same endpoints with any `group_by`. The one owner of flat,
ungrouped lists is `query_issues` (`IssuePage`, [work-svc-api.md §4](work-svc-api.md#4-filter-and-sort-issuewhere));
boards have no `group_by=none`. Both use the one count model `GroupCount`. Data rules:
[work-svc-data.md](work-svc-data.md) (decisions D1–D15 in its §0); events: [events-outbox.md](events-outbox.md);
models and the rest of the API: [work-svc-api.md](work-svc-api.md). Module `app/features/board.py`, models
`app/schemas/board.py`.

## 1. Endpoints
| Method | Path | operationId | Response |
|---|---|---|---|
| GET | `/api/v1/boards/{scope}/{scope_id}` | `get_board` | `BoardOut`; ETag, 304 |
| POST | `/api/v1/boards/{scope}/{scope_id}/query` | `query_board` | `BoardOut` for a filter body (`where: IssueWhere`) |
| GET | `/api/v1/boards/{scope}/{scope_id}/columns/{key}` | `get_board_page` | `BoardColumnPage` |
| GET | `/api/v1/boards/{scope}/{scope_id}/counts` | `get_board_counts` | `BoardCounts` |
| POST | `/api/v1/workspaces/{ws_id}/issues/move` | `move_issues` | `IssueMoveResult` (§8) |

- `scope` ∈ team, project, iteration, view, my_assigned, my_created, my_subscribed. `scope_id` = the team, project,
  iteration or view id; for `my_*` the workspace id.
- Cedar: the scope's read action (team → `team.read`, project → `project.read`, iteration → `team.read` of its team,
  view → `view.read`, `my_*` → `workspace.read`), and every row passes the `issue.read` shape filter
  ([work-svc-data.md §6.3](work-svc-data.md#63-cedar-on-lists-d5)). Moves: `issue.update` per shape.

## 2. Parameters
| Param | Values | Default |
|---|---|---|
| `group_by` | `GroupBy`: status, assignee, priority, project, label, iteration, milestone | status |
| `sort` | `IssueSortField` (the one StrEnum in `schemas/query.py`, also used by `IssueSort.field`) | manual |
| `closed_window` | `ClosedWindow`: P1D, P7D, P14D, P30D, P90D, all (`all` only with group_by=status in a team or project) | P30D |
| `include_archived` | bool | false |
| `limit` | `get_board`: cards per open column 1..50, per closed column 1..20; `get_board_page`: 1..100 | 50 open, 20 closed |

- The defaults are the caps of `get_board`: group_by=status gives at most 4 × 50 + 2 × 20 = 240 cards. Other
  `group_by` values send cards for the first 24 groups (10 per group by default, `limit` ≤ 10) and counts plus a
  cursor for the rest: also ≤ 240 cards. More cards per column come from `get_board_page`.

## 3. Response
```json
{
  "scope": {"kind": "team", "id": "…"}, "group_by": "status", "sort": "manual", "closed_window": "P30D",
  "sync_id": 81234, "pending": ["0193…"], "exact": true, "candidates_truncated": false,
  "columns": [
    {"key": "Backlog", "count": 412, "estimate_sum": 380, "cards": [{"…": "IssueCard"}], "next_cursor": "WzEsIjZm…"},
    {"key": "Done", "count": 57, "estimate_sum": 93, "cards": [], "next_cursor": null,
     "window": {"since": "2026-11-17T09:00:00Z"}}
  ],
  "meta": {
    "versions": {"workspace": 12, "teams": {"<team_id>": 34}},
    "teams": [{"id": "…", "key": "ENG", "name": "…", "color": "…", "estimate_type": "…"}],
    "labels": [{"id": "…", "name": "…", "color": "…", "team_id": null}],
    "people": [{"id": "…", "name": "…", "avatar_url": "…"}],
    "projects": [{"id": "…", "name": "…", "color": "…", "icon": "…", "status": "…"}],
    "milestones": [{"id": "…", "project_id": "…", "name": "…"}],
    "iterations": [{"id": "…", "number": 7, "starts_at": "…", "ends_at": "…", "state": "current"}]
  }
}
```
- `cards` hold the one `IssueCard` ([work-svc-api.md §3](work-svc-api.md#3-models)): no description, `label_ids`
  instead of label objects, `task_count`/`task_done`, blocked counts, `sort_key`, `closed_at`, `version`.
- group_by=status lists all six columns, empty ones too. Other groups list non-empty groups in natural order
  (priority 1..4 then 0, people by name, null last), each with count, estimate sum, first cards and a cursor.
- `candidates_truncated: true` when a my_created or my_subscribed candidate set hit 5,000 (the newest are kept).
- A column is `BoardColumn = GroupCount + {cards, next_cursor, window?}`; `GroupCount = {key, count, estimate_sum}` is
  defined once in [work-svc-api.md §3](work-svc-api.md#3-models). `BoardColumnPage = {key, cards, next_cursor}`;
  `BoardCounts = {sync_id, exact, columns: GroupCount[]}`.

## 4. Hot SQL and indexes
Everything runs in one `read_snapshot` (REPEATABLE READ READ ONLY, `plan_cache_mode = force_custom_plan`), with
statuses and `archived_at IS NULL` as literals ([work-svc-data.md §6.6](work-svc-data.md#66-snapshots-and-query-plans-d14)).
Team scope, group_by=status — open columns use `ix_issues_team_open`:
```sql
SELECT c.* FROM (VALUES ('Backlog'::work.status), ('Ready'), ('InProgress'), ('Waiting'), ('Hold')) s(status)
CROSS JOIN LATERAL (
  SELECT <card columns> FROM work.issues i
  WHERE i.team_id = :team AND i.status = s.status
    AND i.archived_at IS NULL AND i.status IN ('Backlog','Ready','InProgress','Waiting','Hold')
  ORDER BY i.sort_key, i.id LIMIT 51) c;
```
Closed columns use `ix_issues_team_closed`: the same shape over `('Done'), ('Canceled')` with `i.status IN
('Done','Canceled') AND i.closed_at >= :since`, `ORDER BY i.closed_at DESC, i.id DESC LIMIT 21`.
Counts are index-only on the same two indexes (INCLUDE estimate):
```sql
SELECT status, count(*), coalesce(sum(estimate), 0) FROM work.issues
WHERE team_id = :team AND archived_at IS NULL AND status IN ('Backlog','Ready','InProgress','Waiting','Hold') GROUP BY status
UNION ALL
SELECT status, count(*), coalesce(sum(estimate), 0) FROM work.issues
WHERE team_id = :team AND archived_at IS NULL AND status IN ('Done','Canceled') AND closed_at >= :since GROUP BY status;
```
- Card extras, one query each over the ≤ 240 page ids (the `get_board` cap, §2) (DataLoader): `label_ids` (issue_labels PK), blocked counts
  (relation indexes, blockers not Done/Canceled), people by id.
- Watermark: `leases` (sequencer row), `outbox` through `ix_outbox_ws`, `team_heads` (§7).

| Scope | Index | Notes |
|---|---|---|
| project | `ix_issues_project` | closed window filtered index-only (INCLUDE closed_at), then top-N |
| iteration | `ix_issues_iteration` | small sets; closed columns sorted in memory |
| my_assigned | `ix_issues_assignee_open`, `ix_issues_assignee_closed` | same SQL with `assignee_id = :me` |
| my_created | `ix_issues_creator` | newest 5,000 candidates, then window grouping |
| my_subscribed | `ix_issue_subscriptions_user`, then PK | newest 5,000 candidates |
| view | compiled `IssueWhere` | plan classes A / A′ / B ([work-svc-data.md §6.4](work-svc-data.md#64-filters-and-sorts-compiled-to-sql)) |

Other `group_by` values and non-manual sorts use the window-function path of work-svc-data.md §6.4.

## 5. Closed window and column cursors
- Done and Canceled show issues closed inside `closed_window` (default 30 days), newest first; `count` counts the
  window. `get_board_counts?closed_window=all` gives totals on demand (index-only, ~10 ms for 100k rows).
- Each column pages on its own. `next_cursor` is the one cursor format (work-svc-data.md §6.2) over the column's
  order: open `(sort_key, id)`, closed `(closed_at, id)` descending. `get_board_page` returns the next `limit`
  cards (default 50 open or 20 closed, up to 100). A cursor is bound to scope, params and column (400 on mismatch).
- Cursors do not freeze data: a card that moved after page 1 can show twice or be skipped; the client dedupes by id,
  and frames fix positions.

## 6. Metadata block
- `meta` holds the workspace meta (teams, workspace labels) and the team labels of the scope's teams, plus only the
  people, projects, milestones and iterations **referenced by the returned cards**. Team, project and iteration scopes pick
  them from the cached team meta ([work-svc-data.md §7](work-svc-data.md#7-redis-cache-d4), one `MGET`); multi-team
  scopes (my_*, multi-team views) load them by id (one loader query per kind), never every readable team's meta.
- `meta.versions` lists the workspace version and the versions of the teams the cards belong to. Pickers and the
  client's full team meta come from `get_team_meta` / `get_workspace_meta` (lazy, cacheable by version; the client
  skips the fetch when versions match).
- Bound: ≤ 240 cards reference ≤ 240 people and projects, so `meta` stays a few tens of KB whatever the team size.
- NON_AGENTIC=TRUE: no agent users in `people`; agent assignees on cards are null (work-svc-data.md §8).

## 7. Watermark, ETag and deltas
- `sync_id` = the sequencer head read inside the snapshot. `pending` = `event_id`s of outbox rows visible in the
  snapshot (committed, not yet sequenced). The snapshot contains every event with a smaller or equal `sync_id` and
  every pending event. No xid and no snapshot-xmin cursor (D1).
- Client rule: skip a frame when `frame.sync_id ≤ board.sync_id` or `frame.event_id ∈ board.pending`; apply every
  other frame.
- Counts stay exact by a per-issue record, because frame `data` is current state (several events of one issue can
  arrive with the same `data`). The client keeps, per issue id, the (version, group, counted) it last counted, taken
  from the loaded card or else from the first frame's `before` (the state before that event). A frame moves counts
  only when `data.version` > the recorded version: from the recorded group to `data`'s group (`counted` = live and,
  if closed, `closed_at` inside the window), then it records the new values. A frame with `data.version` ≤ the
  recorded version patches only fields without a version (blocked counts in `data.cards`). Example: A→B (seq 1) and
  B→C (seq 2) hydrated together both carry `data` = C: frame 1 moves A→C and records C; frame 2 changes nothing.
- More than 500 pending: `pending: []`, `exact: false`; the client applies every frame and refetches
  `get_board_counts` once the stream says `ready`.
- Window start: `since` = now() truncated to the hour minus `closed_window`; the closed SQL and the ETag use the same
  value, so a stored board is revalidated (not 304) once its window has moved.
- ETag (`get_board` only): `W/"b1-<22 chars>"` = base64url(sha256(scope and params, window `since`, `team_heads` of
  the scope's teams, sorted pending ids, meta versions, readable-shapes hash, NON_AGENTIC, API build)). `team_heads`
  also moves for events of other teams that change this team's cards (`touched_team_ids`: cross-team relations,
  blockers closing, reopening, archived or deleted; [events-outbox.md §3](events-outbox.md#3-writing-events)), so
  `blocked_by_count` (open blockers) stays exact. An equal
  `If-None-Match` → 304 before any card query; the client's stored board and watermark stay valid. Exact without
  the relay: `team_heads` is written in the sequencer's transaction and pending rows are read in the same snapshot.
- Applying a frame to a board: insert or move the card by `(status, sort_key)` or `closed_at` when the position is
  inside the loaded range, otherwise drop the card and keep the count; `deleted` or `lost` removes it;
  `team.reranked` refetches that column.

## 8. Moves (status + sort_key)
```json
POST /api/v1/workspaces/{ws_id}/issues/move        (Idempotency-Key)
{"ids": ["…"], "status": "InProgress", "after_id": "…", "before_id": null}
→ 200 {"items": [{"…": "IssueCard"}]}
```
- 1..500 ids, placed in the given order. With `after_id`/`before_id` all ids share one team, and the neighbours must be
  live issues in the target column of that team; otherwise 409 "neighbour moved" and the client refetches the
  column. Without neighbours: top of the target open column; a closed target orders by `closed_at`.
- One transaction: lock the ids in id order (`FOR NO KEY UPDATE`), Cedar `issue.update` per shape, the column lock
  `pg_advisory_xact_lock(hashtextextended('rank:' || team_id || ':' || status, 0))` per target (team, status) in
  sorted order ([work-svc-data.md §5](work-svc-data.md#5-sort-keys-d2)), then read the neighbours' keys, keys =
  `rank.n_between(after.sort_key, before.sort_key, n)` (jittered), one `UPDATE … FROM unnest(:ids, :keys)` setting
  status, sort_key, closed_at / completed_at / canceled_at, `version + 1`, updated_at; `project_stats` deltas; one
  `issue.updated` event per issue (`changes {status?, sort_key}`, full `before`).
- A key past 48 chars makes the relay `maintenance` role rebalance that column (work-svc-data.md §5).
- Multi-team scopes (my_*, multi-team views): a drag changes status only; the issue goes to the top of its own
  team's column. PATCH `status` and bulk status changes use the same placement.

## 9. Frontend (frontend session)
- Client: Hey API SDK `getBoard`, `queryBoard`, `getBoardPage`, `getBoardCounts`, `moveIssues` after
  `npm run api:sync`; types from `~/api/types` (`BoardOut`, `IssueCard`). Never hand-written request types.
- Query keys stay ours (`src/api/keys.ts`), nested under today's `["ws", ws]` prefix so `reset`, workspace switch and
  clear (`keys.ws(ws)`) cover them: `["ws", ws, "board", scope, scopeId, paramsHash]`, extra pages `[..., "col",
  key]`, meta `["ws", ws, "meta", "team", teamId]` seeded from `board.meta` and `get_team_meta`. They replace the one
  `["ws", ws, "issues"]` list for boards and lists; detail views keep `["issue", id]` and refetch on
  `description_changed`.
- TanStack Query: `staleTime` 30 s; the queryFn sends `If-None-Match` with the stored ETag and returns the cached
  entry on 304.
- IndexedDB (idb-keyval persister): a board entry stores cards, counts, `sync_id`, `pending` and ETag together, so a
  reload paints from disk and revalidates. The stream resume cursor is persisted in the same write (today it sits in
  localStorage and can run ahead of the cache).
- Realtime applier: §7 plus [events-outbox.md §5.2](events-outbox.md#52-frames) (version guard, `lost`, `reset` →
  refetch boards, `resync` → catch-up). Task writes arrive as issue frames with new counts: no full-list invalidation.
- Moves: `onMutate` reorders locally; `onSuccess` writes the returned cards (server keys, version); errors roll back
  with a toast. Each `mutate()` sends one `Idempotency-Key` (`crypto.randomUUID()`), reused on retry.
- Virtualized columns; labels render from `label_ids` + meta. Files ≤ 200 lines in `components/custom/board/`;
  `components/ui/` is not edited.
- Interim (R85): until these endpoints exist, the Kanban board and the status list (`components/custom/board/`) read
  the flat `["ws", ws, "issues"]` cache and a drag PATCHes `status` and `sort_order` through `useUpdateIssue`
  (`useMoveIssue`; tied neighbours are spread with one extra PATCH each). `columns.ts`, `place.ts` and
  `useMoveIssue.ts` hold all of that, so `get_board` / `move_issues` replace them there.

## 10. Budgets and checks
| Step (team with 5k open, warm) | Budget |
|---|---|
| snapshot, authz rows, readable shapes (cached) | 2 ms |
| meta (Redis MGET, cards' references) | 1–2 ms |
| open and closed columns | 4–8 ms |
| counts | 2–5 ms |
| card extras and people | 2–4 ms |
| validate and serialize ≤ 240 cards | ~1 ms |
| total | 15–25 ms; p95 < 150 ms with cold caches |

Payload ≤ 240 cards, ≤ 256 KB raw, ≤ 64 KB gzip (240 cards ≈ 182 KB raw at the measured 0.76 KB per card, plus
the card-referenced meta), measured on the seed team. Plan slice 8 checks every query above with EXPLAIN on the seed:
the index names listed here, no Seq Scan, the 5k-open / 100k-closed team inside budget, and equal buffers for page 1 and page 50.
