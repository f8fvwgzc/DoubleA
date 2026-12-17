# work-svc API surface (R47)

Linear-level REST API for workspace → teams → projects → issues (fixed statuses) → tasks. [api.md](api.md) still
holds (prefix `/api/v1`, PATCH sends changed fields and returns the full object, FastAPI errors). Data rules:
[work-svc-data.md](work-svc-data.md); boards and moves: [board-list.md](board-list.md); events:
[events-outbox.md](events-outbox.md). Decisions D1–D15: [work-svc-data.md §0](work-svc-data.md#0-decisions).

## 1. Conventions
- **operationId = route function name**, snake_case (`generate_unique_id_function=lambda r: r.name`). A startup
  assertion over the operations in `app.openapi()["paths"]` only (hidden routes such as `entra_start` do not count)
  and `tests/operation_ids.txt` keep them unique; Hey API turns `list_teams` into `listTeams`. The `/rpc`
  routes leave the schema (`include_in_schema=False`, set in `libs/common`).
- **Pages**: `?cursor&limit` (default 50, max 200; `export_team_issues` 1,000) → `{items, next_cursor}`, one cursor
  format ([work-svc-data.md §6.2](work-svc-data.md#62-keyset-pagination-and-the-cursor)); a foreign cursor → 400.
- **Idempotency-Key**: optional on mutating POSTs, required on `bulk_*`; replays carry `Idempotent-Replayed: true`
  ([events-outbox.md §7](events-outbox.md#7-idempotency-d7)).
- **Errors**: 401; 403 Cedar; 404; 409 state (archived team or project, neighbour moved, last owner or admin, iteration
  overlap, duplicate name); 422 validation, filter limits, "add a team, project or assignee filter"; 400 bad cursor.
- **Writes** end in `events.commit` and return the post-write object with `version`. No `If-Match` yet.
- **Lists** authorize by Cedar shapes, never per row ([work-svc-data.md §6.3](work-svc-data.md#63-cedar-on-lists-d5)).
  "+shapes" below = the read action shown, then the batched shape filter for the listed entity: `issue.read` for
  issues and tasks, `team.read` for teams and iterations, `project.read` for projects.

## 2. Routes
St: E exists, C changes, N new, R removed. Paths under `/api/v1`. Routes not listed (auth, admin, agentic, agents,
agent runs, repositories, settings, search, files, config) do not change in U7. Every C/R row that renames an
operationId, changes a path parameter, a method or a response shape is a breaking client change: the frontend
change and `npm run api:sync` land in the same slice (plan coordination row).

| St | Route | operationId | Cedar | Request → response |
|---|---|---|---|---|
| | **Workspace, members, refdata** (`workspaces.py`, `refdata.py`) | | | |
| E | GET /workspaces/{ws_id} | get_workspace | workspace.read | → WorkspaceOut |
| N | PATCH /workspaces/{ws_id} | update_workspace | workspace.update | WorkspaceUpdate → WorkspaceOut |
| C | GET /workspaces/{ws_id}/members | list_members | workspace.read | ?q&role&team_id&cursor&limit → MemberPage (keyset lower(name), id) |
| C | PUT /workspaces/{ws_id}/members | invite_member | member.manage | MemberIn → MemberOut (upsert, enum role); agent users → 409 and new `@agents.doublea.local` addresses → 422 (agents join only through the agents routes) |
| N | DELETE /workspaces/{ws_id}/members/{user_id} | remove_member | member.manage | → 204; drops team/project memberships; last admin → 409; an agent user → 409 (retire agents with `DELETE /agentic/agents/{key}`: removing the membership would leave the agent with no home workspace and its key taken for good) |
| N | GET /workspaces/{ws_id}/meta | get_workspace_meta | workspace.read | → WorkspaceMeta (cached, D4) |
| N | GET /teams/{team_id}/meta | get_team_meta | team.read | → TeamMeta (cached, D4) |
| | **Teams** (`teams.py`) | | | |
| C | GET /workspaces/{ws_id}/teams | list_teams | workspace.read +shapes | ?include_archived → list[TeamOut] |
| C | POST /workspaces/{ws_id}/teams | create_team | team.create | TeamCreate → TeamOut (one tx, `team_counters` row) |
| E | GET /teams/{team_id} | get_team | team.read | → TeamOut |
| C | PATCH /teams/{team_id} | update_team | team.update | TeamUpdate (name, description, color; the key never changes; cadence is `PUT /teams/{id}/iteration-settings`) → TeamOut |
| N | POST /teams/{team_id}/archive, …/restore | archive_team, restore_team | team.delete | → TeamOut |
| C | GET /teams/{team_id}/members | list_team_members | team.read | → list[TeamMemberOut], owners first, then by name |
| E | PUT /teams/{team_id}/members | invite_to_team | team.invite | TeamMemberIn → TeamMemberOut (adds a workspace member or changes the role; demoting the last owner → 409) |
| C | DELETE /teams/{team_id}/members/{user_id} | remove_from_team | team.invite | → 204; drops the team's project memberships; not in the team → 404; last owner → 409 |
| N | POST /teams/{team_id}/leave | leave_team | team.leave | → 204 (same rules) |
| | **Projects, milestones** (`projects.py`, `milestones.py`) | | | |
| C | GET /workspaces/{ws_id}/projects | list_workspace_projects | workspace.read +shapes | ?team_id&status&lead_id&q&include_archived&sort&cursor → ProjectPage (progress from project_stats) |
| N | GET /teams/{team_id}/projects | list_team_projects | team.read | same params → ProjectPage |
| C | POST /teams/{team_id}/projects | create_project | project.create | ProjectCreate (+ lead_id, icon) → ProjectOut |
| E | GET /projects/{project_id} | get_project | project.read | → ProjectOut |
| C | PATCH /projects/{project_id} | update_project | project.update | ProjectUpdate → ProjectOut |
| N | POST /projects/{project_id}/archive, …/restore | archive_project, restore_project | project.update | → ProjectOut |
| N | GET /projects/{project_id}/members | list_project_members | project.read | → list[ProjectMemberOut] |
| C | PUT /projects/{project_id}/members | set_project_member | project.assign_lead | ProjectMemberIn → ProjectOut (one lead: the old lead becomes member) |
| N | DELETE /projects/{project_id}/members/{user_id} | remove_project_member | project.assign_lead | → 204 |
| N | GET /projects/{project_id}/milestones | list_milestones | project.read | → list[MilestoneOut] (+ counts) |
| E | POST /projects/{project_id}/milestones | create_milestone | milestone.write | MilestoneIn → MilestoneOut |
| C | PATCH /milestones/{milestone_id} | update_milestone | milestone.write | MilestoneUpdate (all optional) → MilestoneOut |
| C | DELETE /milestones/{milestone_id} | delete_milestone | milestone.write | → 204; one `milestone.deleted` event |
| | **Iterations** (`iterations.py`, R84, [iterations.md](iterations.md); never "cycles") | | | |
| C | GET /teams/{team_id}/iterations | list_iterations | team.read | → list[IterationOut] (state by the team's time zone, issue_count, done_count) |
| C | POST /teams/{team_id}/iterations | create_iteration | team.update | IterationIn {starts_on, ends_on, name?, goal?} → IterationOut (team row locked; overlap → 409) |
| C | PATCH /iterations/{iteration_id} | update_iteration | team.update | IterationUpdate → IterationOut (new dates make it hand-made: the cadence leaves it alone) |
| C | POST /iterations/{iteration_id}/close | close_iteration | team.update | IterationClose {destination: next\|backlog\|iteration id} → IterationClosed; moved issues synced |
| C | DELETE /iterations/{iteration_id} | delete_iteration | team.update | → 204 (planned only, else 409); its issues go to no iteration |
| C | GET /teams/{team_id}/iteration-settings | get_iteration_settings | team.read | → IterationSettingsOut (cadence + periods) |
| C | PUT /teams/{team_id}/iteration-settings | save_iteration_settings | team.update | IterationSettings → IterationSettingsOut (re-plans; auto needs an anchor) |
| C | POST /teams/{team_id}/iteration-settings/preview | preview_iteration_settings | team.update | IterationSettings → IterationSettingsOut, nothing saved |
| | **Team labels** (`labels.py`, R83) | | | |
| C | GET /teams/{team_id}/labels | list_team_labels | team.read | → list[LabelOut] (team labels first, then workspace labels; issue_count) |
| C | POST /teams/{team_id}/labels | create_team_label | team.update | TeamLabelIn → LabelOut (name unique among the team's and workspace labels, else 409) |
| C | PATCH /labels/{label_id} | update_label | team.update (team label) / workspace.update | LabelUpdate → LabelOut |
| C | DELETE /labels/{label_id} | delete_label | team.update (team label) / workspace.update | → 204; the label comes off its issues |
| | **Issues** (`issues.py`, `issue_query.py`, `issue_bulk.py`, `history.py`) | | | |
| N | POST /workspaces/{ws_id}/issues/query | query_issues | workspace.read +shapes | IssueQuery → IssuePage (§4) |
| N | GET /teams/{team_id}/issues/export | export_team_issues | team.read +shapes | ?closed_window&cursor&limit≤1000 → IssuePage, keyset (team_id, number) |
| C→R | GET /workspaces/{ws_id}/issues | list_workspace_issues | workspace.read | unchanged until the frontend uses boards, then removed |
| R | POST /workspaces/{ws_id}/issues/search | search_issues | — | replaced by query_issues (unused by the UI) |
| C | POST /issues | create_issue | issue.create (Project) | IssueCreate (+ id?, after_id?) → IssueOut 201 |
| C | GET /issues/{issue_ref} | get_issue | issue.read | ref = uuid or `KEY-n` → IssueDetail |
| C | PATCH /issues/{issue_id} | update_issue | issue.update (+ issue.create on a new project) | IssueUpdate (+ project_id in the team, added/removed_label_ids) → IssueOut |
| C | DELETE /issues/{issue_id} | delete_issue | issue.delete | → 204; its favorites go in the same tx |
| N | POST /issues/{issue_id}/archive, …/restore | archive_issue, restore_issue | issue.update | → IssueOut (§6) |
| N | POST /workspaces/{ws_id}/issues/move | move_issues | issue.update per shape | IssueMove → IssueMoveResult ([board-list.md §8](board-list.md#8-moves-status--sort_key)) |
| N | POST /workspaces/{ws_id}/issues/bulk-update | bulk_update_issues | issue.update per shape (+ issue.create) | IssueBulkUpdate → IssueBulkResult (§5) |
| N | POST /workspaces/{ws_id}/issues/bulk-archive, …/bulk-restore | bulk_archive_issues, bulk_restore_issues | issue.update per shape | IssueIds → IssueBulkResult |
| N | GET /issues/{issue_id}/history | list_issue_history | issue.read | ?entities&cursor&limit≤100 → IssueHistoryPage (§7) |
| | **Boards** (`board.py`) | | | [board-list.md §1](board-list.md#1-endpoints) |
| N | GET /boards/{scope}/{scope_id}, POST …/query | get_board, query_board | scope read +shapes | → BoardOut |
| N | GET /boards/{scope}/{scope_id}/columns/{key}, …/counts | get_board_page, get_board_counts | scope read +shapes | → BoardColumnPage, BoardCounts |
| | **Relations, subscriptions** (`relations.py`, `subscriptions.py`) | | | |
| C | GET /issues/{issue_id}/relations | list_relations | issue.read | → list[RelationView] |
| C | POST /issues/{issue_id}/relations | add_relation | issue.update (source) + issue.read (target) | RelationIn {related_issue_id, kind} → RelationView; blocks iteration → 409 |
| C | DELETE /issues/{issue_id}/relations/{relation_id} | delete_relation | issue.update | → 204 (path moves from /relations/{id}) |
| N | GET /issues/{issue_id}/subscribers | list_issue_subscribers | issue.read | → IssueSubscribers {user_ids, subscribed} |
| N | PUT, DELETE /issues/{issue_id}/subscription | subscribe_issue, unsubscribe_issue | issue.subscribe | → IssueSubscribers |
| N | PUT /issues/{issue_id}/subscribers | add_issue_subscribers | issue.update | {user_ids ≤ 50} → IssueSubscribers |
| | **Tasks, comments** (`tasks.py`, `comments.py`) | | | |
| C | GET /issues/{issue_id}/tasks | list_tasks | issue.read | → list[TaskOut] |
| C | POST /issues/{issue_id}/tasks | create_task | task.write | TaskCreate → TaskOut 201; also an `issue.updated` with counts |
| N | POST /issues/{issue_id}/tasks/bulk | bulk_create_tasks | task.write | {tasks: 1..100} → list[TaskOut]; agentic `accept_tasks` uses it |
| C | PATCH /tasks/{task_id}, DELETE /tasks/{task_id} | update_task, delete_task | task.write | TaskUpdate → TaskOut / 204; issue counts event |
| N | POST /tasks/{task_id}/move | move_task | task.write | {after_id?, before_id?} → TaskOut (float midpoint) |
| N | POST /workspaces/{ws_id}/tasks/query | query_tasks | workspace.read +shapes | TaskQuery → TaskPage (my tasks, batch by issue ids) |
| N | POST /workspaces/{ws_id}/tasks/bulk-update | bulk_update_tasks | task.write per shape | TaskBulkUpdate → TaskBulkResult |
| C | GET /issues/{issue_id}/comments | list_comments | issue.read | ?cursor&limit → CommentPage, keyset (created_at, id) |
| C | POST /issues/{issue_id}/comments | add_comment | comment.create | CommentIn → CommentOut 201 (mentions parsed) |
| N | PATCH /comments/{comment_id}, DELETE … | update_comment, delete_comment | comment.update, comment.delete | CommentUpdate → CommentOut / 204 |
| | **Labels, views, favorites** (`labels.py`, `views.py`, `favorites.py` split out of `inbox.py`) | | | |
| C | GET /workspaces/{ws_id}/labels | list_labels | workspace.read | ?team_id → list[LabelOut] |
| C | POST /workspaces/{ws_id}/labels | create_label | label.create (Workspace or Team) | LabelIn → LabelOut; duplicate name → 409 |
| N | PATCH /labels/{label_id}, DELETE … | update_label, delete_label | label.manage | LabelUpdate → LabelOut / 204 (one `label.deleted`) |
| C | GET /workspaces/{ws_id}/views, POST … | list_views, create_view | view.read per view; view.create | ViewIn (where: IssueWhere, sort: IssueSort[], group_by: GroupBy; stored in the columns `views.filters` and `views.order_by`) → ViewOut |
| N | GET /views/{view_id} | get_view | view.read | → ViewOut |
| C | PATCH /views/{view_id} (was PUT), DELETE … | update_view, delete_view | view.update, view.delete | ViewUpdate → ViewOut / 204 |
| C | GET /views/{view_id}/issues | view_issues | view.read +shapes | ?cursor&limit → IssuePage |
| E | GET /workspaces/{ws_id}/favorites | list_favorites | workspace.read | → list[FavoriteOut] |
| C | POST /workspaces/{ws_id}/favorites | add_favorite | workspace.read + read of the target | FavoriteIn → FavoriteOut (upsert, private event) |
| N | PATCH /favorites/{favorite_id} | update_favorite | favorite.update (owner only) | {sort_order} → FavoriteOut |
| C | DELETE /favorites/{favorite_id} | remove_favorite | favorite.update (owner only) | → 204, private event |
| | **Notifications, realtime** (`notifications/` replaces `inbox.py`; `realtime.py`) | | | |
| C | GET /workspaces/{ws_id}/notifications | list_notifications | notification.read (inbox) | ?unread&cursor&limit → NotificationPage (activity_at DESC, id DESC) |
| N | GET /workspaces/{ws_id}/notifications/unread-count | get_unread_count | notification.read (inbox) | → {count} |
| C | POST /notifications/{notification_id}/read, …/archive | mark_notification_read, archive_notification (were mark_read, archive) | notification.update | → NotificationOut (private event) |
| C | POST /workspaces/{ws_id}/notifications/read-all | read_all_notifications (was read_all) | notification.update (inbox) | → {count} (set-based, one private event) |
| N | GET, PUT /workspaces/{ws_id}/notification-settings | get_notification_settings, set_notification_settings | notification.read / notification.update (inbox) | list[NotificationSetting] |
| C | GET /stream (SSE), GET /ws, GET /workspaces/{ws_id}/sync | stream, websocket, sync | workspace.read + per-event shapes | frames; `/sync` keeps `SyncPage {events, last_sync_id, reset}` ([events-outbox.md §5.2](events-outbox.md#52-frames)) |

"(inbox)" = the synthetic `Notification::"<user_id>:<ws_id>"` with `owner = principal` and parent the Workspace: list,
count, read-all and settings routes have no single row, so Cedar decides on the principal's own inbox.

## 3. Models
All models below are defined once (`app/schemas/`); frames, pages and boards reuse them.
- `IssueCard` (the one card): id, team_id, project_id, milestone_id, iteration_id, number, identifier, title, status,
  priority, estimate, assignee_id, `creator_id: uuid | None` (null for an agent under NON_AGENTIC=TRUE), due_date, sort_key, label_ids, task_count, task_done,
  blocked_by_count (open blockers), blocks_count, completed_at, canceled_at, closed_at, archived_at, created_at,
  updated_at, version. No comment or attachment counts.
- `IssueOut` = IssueCard + description + `labels` (embedded LabelOut, kept because context-svc reads `issue.labels[]`).
  `IssueDetail` = IssueOut + `relations: list[RelationView]` + `subscribed`.
- `RelationOut` (stored shape, events and context-svc): id, issue_id, related_issue_id, type, creator_id, created_at.
  `RelationView` (UI): id, kind (blocks, blocked_by, related, duplicate_of, duplicated_by, seen from this issue),
  other: `IssueRef {id, identifier, title, status, team_id}`, creator_id, created_at. Stored as blocks/related/duplicate;
  `related` as (least, greatest).
- `TaskOut` + updated_at; `TaskCard` = TaskOut without `description` (frames carry `description_changed` instead).
  `CommentOut` + edited_at, updated_at; `CommentCard` = id, issue_id, parent_id, author_id, created_at, edited_at,
  version (no body; the detail view refetches `list_comments`). `ProjectOut` + icon, archived_at, progress from
  project_stats; `IterationOut` + state, issue_count, done_count, scope_estimate, done_estimate; `MilestoneOut` + counts;
  `NotificationOut` + group_key, reasons, count, actor_user_ids, activity_at, important.
- `GroupCount = {key, count, estimate_sum}`: the one count model of `IssuePage.counts` and of board columns and
  `BoardCounts` ([board-list.md §3](board-list.md#3-response)).
- Enums in `app/schemas/query.py`, one each: `IssueSortField`, `GroupBy` (status, assignee, priority, project,
  label, iteration, milestone), `ClosedWindow` (P1D, P7D, P14D, P30D, P90D, all).
- Pages: `IssuePage {items: IssueCard[], next_cursor, counts?: GroupCount[]}`; MemberPage, ProjectPage, TaskPage,
  CommentPage, NotificationPage, IssueHistoryPage share `{items, next_cursor}`.

## 4. Filter and sort (IssueWhere)
`IssueQuery {where?, sort?: IssueSort[≤ 3], include_archived?, cursor?, limit? (1..200, 50), counts_by?: GroupBy}`,
with `counts_by` ∈ status, priority, assignee, project, iteration (the board's `group_by` values). `query_issues` is the
one owner of flat lists ([board-list.md](board-list.md) has no `group_by=none`). `IssueWhere` is recursive (`app/schemas/query.py`):

| Key | Comparator: operators |
|---|---|
| `and`, `or` (≤ 20 each), `not` | nested IssueWhere |
| team_id, project_id | eq, neq, in, nin (lists ≤ 500) |
| milestone_id, iteration_id (+ `is_current`), assignee_id, creator_id (+ `is_me`) | the above + `null` (true = IS NULL) |
| status | eq, neq, in, nin |
| priority, estimate (+ `null`) | eq, neq, in, nin, lt, lte, gt, gte |
| due_date | eq, lt, lte, gt, gte, null, within_days |
| created_at, updated_at, completed_at | lt, lte, gt, gte, null, since_days |
| labels | some, every, none (EXISTS on issue_labels), empty |
| relations | blocked, blocking (open blockers only) |
| subscribed, q | bool; string 3..200 (title, trigram; `KEY-n` resolved first) |

```json
{"where": {"and": [{"status": {"in": ["Ready", "InProgress"]}}, {"priority": {"lte": 2}},
                   {"or": [{"assignee_id": {"is_me": true}}, {"labels": {"some": ["<label-id>"]}}]}]},
 "sort": [{"field": "priority"}, {"field": "manual"}], "limit": 50}
```
- Keys in one object are ANDed. `neq` / `nin` include NULL ("not Ann" includes unassigned). `archived_at IS NULL`
  applies unless `include_archived`, outside the tree, as a literal. The readable-shape scope is always ANDed.
- Limits (422): depth ≤ 4, ≤ 50 leaf predicates, lists ≤ 500, ≤ 3 sort keys, and the plan classes of
  [work-svc-data.md §6.4](work-svc-data.md#64-filters-and-sorts-compiled-to-sql).
- `IssueSort {field: IssueSortField (manual | priority | status | created | updated | completed_at | due_date |
  estimate | title), dir: asc | desc, nulls: first | last}` (expressions and null sentinels:
  [work-svc-data.md §6.4](work-svc-data.md#64-filters-and-sorts-compiled-to-sql)); default `[priority, manual]`; `id` is always appended.
- `counts` run last, the same WHERE without the cursor, inside a SAVEPOINT (`db.begin_nested()`): `SET LOCAL
  statement_timeout = '300ms'`, the count query, `SET LOCAL statement_timeout = '2s'`, release. On timeout: ROLLBACK
  TO SAVEPOINT (which also restores 2 s), `counts: null`; the snapshot transaction stays usable.
- v1 `IssueFilter` remains only as the body of `search_issues` until it is removed; R2 converts saved views.

## 5. Bulk operations (`issue_bulk.py`)
- `IssueBulkUpdate {ids: 1..500, patch}`; patch: status, priority, estimate, assignee_id, project_id, milestone_id,
  iteration_id, due_date (explicit null clears), added_label_ids, removed_label_ids (≤ 20 each). `IssueIds {ids: 1..500}`.
  `IssueBulkResult {items: IssueCard[], unchanged_ids}`.
- One transaction, about 12 statements whatever N is: idempotency row → lock the rows `FOR NO KEY UPDATE` in id
  order (missing → 404 listing ids) → Cedar per shape (any deny → 403 listing ids, nothing written) → validate with
  hash maps (estimate scale per team, iteration/project in the issue's team, milestone in the project, labels in scope,
  assignee is a member, added ∩ removed = ∅; all errors in one 422) → diff (no-ops go to `unchanged_ids`) → one
  UPDATE (status times, closed_at, top-of-column sort_key for open targets, `version + 1`) → label INSERT … ON
  CONFLICT DO NOTHING / DELETE … RETURNING → `counters.apply` → one event per changed issue → COMMIT.
- All or nothing. Clients split larger selections into chunks of 500, one Idempotency-Key each. Notifications come
  from the observers. `bulk_update_tasks` follows the same steps (locks parent issues, then tasks, in id order).

## 6. Archive and restore
- Issues: `archived_at` set or cleared, idempotent (no event when nothing changes). Archived issues leave boards,
  lists, counts and project_stats unless `include_archived`; get_issue, history and relations still serve them.
- Teams and projects: `archived_at`; an archived team drops out of readable scopes unless `include_archived`.
  Creating an issue, project or iteration in an archived team, or an issue in an archived project → 409 (state, not authz).
- Delete stays a hard delete (`issue.delete`); attachments are purged by `maintenance`. Auto-archive is deferred.

## 7. History (`history.py`)
- `IssueHistoryPage {items: [{sync_id, at, actor_id, entity, entity_id, action, changes: {field: {before, after}}}],
  next_cursor}`; `entities` defaults to issue, relation, task, attachment (comments come from `list_comments`).
- `activity_log` rows with `issue_id = :x` UNION ALL `related_issue_id = :x`, `created_at >= issue.created_at -
  interval '1 day'` (partition pruning; the day covers clock skew), keyset `id DESC` (`ix_activity_issue`, `ix_activity_related`).
- `before` / `after` from the `before` and `changes` columns; rows written before U7 have no `before`, and only
  those whose issue could be resolved at R5 have `issue_id` ([events-outbox.md §9](events-outbox.md#9-partitions-d9)). History
  older than `activity_retention_days` (400) is dropped with its partition.

## 8. Cedar changes
`schema.cedarschema`. One change to an existing line: `label.create` moves out of the shared declaration (a second
declaration of it would fail `cedar.validate()` and stop work-svc at startup):
```
- action "team.create", "label.create", "view.create" in ["create"] appliesTo { principal: User, resource: Workspace, context: Ctx };
+ action "team.create", "view.create" in ["create"] appliesTo { principal: User, resource: Workspace, context: Ctx };
+ action "label.create" in ["create"] appliesTo { principal: User, resource: [Workspace, Team], context: Ctx };
```
The `member-create` policy stays as is (it already says `resource is Workspace`). Additions:
```
entity Comment in [Issue, Project, Team, Workspace] = { team: Team, project?: Project, author?: User };
entity View in [Team, Project, Workspace] = { owner: User, shared: Bool };
entity Notification in [Workspace] = { owner: User };
entity Favorite in [Workspace] = { owner: User };
action "issue.subscribe" in ["read"] appliesTo { principal: User, resource: Issue, context: Ctx };
action "comment.update", "comment.delete" appliesTo { principal: User, resource: Comment, context: Ctx };
action "label.manage" in ["manage"] appliesTo { principal: User, resource: [Workspace, Team], context: Ctx };
action "team.delete" in ["manage"] appliesTo { principal: User, resource: Team, context: Ctx };
action "team.leave" appliesTo { principal: User, resource: Team, context: Ctx };
action "view.read", "view.update", "view.delete" appliesTo { principal: User, resource: View, context: Ctx };
action "notification.read", "notification.update" appliesTo { principal: User, resource: Notification, context: Ctx };
action "favorite.update" appliesTo { principal: User, resource: Favorite, context: Ctx };
```
- New `policies/content.cedar`: `comment-author` (update/delete own), `view-read` (shared or owner), `view-owner`
  (update/delete), `team-label` (label.create on a team the principal is in), `team-leave`, `notification-owner`,
  `favorite-owner`. Synthetic resources: `Notification::"<user_id>:<ws_id>"` (owner = principal) for inbox-wide
  routes; a Favorite row maps to `Favorite { owner: row.user_id }`.
- `guards.cedar`: `team-delete-admin` (forbid unless workspace_admin), `notification-owner-only` (forbid read and
  update unless `resource.owner == principal`: workspace admins too) and `favorite-owner-only` (the same for
  `favorite.update`).
- Tests per role in `tests/test_cedar.py` (an admin is denied another user's notifications), plus
  `test_cedar_invariants.py` and the shape-equivalence test.
