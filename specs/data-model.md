# Data model — work-svc (27 tables)

> **Planned (U7):** new tables, columns, indexes and the 6-revision migration chain are in [work-svc-data.md](work-svc-data.md) and [events-outbox.md](events-outbox.md); this page describes the schema as built today.

Postgres schema `work`. Ids are UUIDv7. Every table has `created_at`/`updated_at` unless noted.
Ids never reach URLs or screens (R79): the public ids are `workspaces.slug`, `teams.key` (ENG),
`issues.identifier` (ENG-12), `tasks.identifier` (ENG-12.3) and `projects.slug_id` (12 hex, URL `<name-slug>-<slug_id>`).
Source of truth: `services/work-svc/app/models/`. Changes only by Alembic migration.

> The user proposed 21 tables in an earlier chat that is not on this machine.
> This list is the Linear-style reconstruction (21), plus `project_members` and `artifacts` for the
> role rules (R11, R13) = 23. Then agents moved into `users` (R23, migration `685873c5841d`) = 22.
> U4 added `repositories` and `workspace_secrets` (migration `bd23acbdca74`) = 24. R82 added the 3 agent chat tables = 27.
> If the original differs, edit this file first, then the models.

## Organization (5)
| # | Table | Key columns |
|---|---|---|
| 1 | `users` | email (unique), name, avatar_url, password_hash, auth_provider, external_id, is_platform_admin, is_active, **kind** (`human`/`agent`), agent_key (unique, oce-svc key), description, created_by. Agents are users (R23): members like people. |
| 2 | `workspaces` | name, slug (unique), owner_id → users |
| 3 | `workspace_members` | workspace_id, user_id, role (`workspace_admin`/`member`/`guest`) — unique (workspace, user) |
| 4 | `teams` | workspace_id, name, key (`ENG` → `ENG-12`), color, estimate_type, estimate_allow_zero, estimate_extended, iteration_auto, iteration_weeks (1-8), iteration_anchor, iteration_ahead, iteration_rollover (next/backlog/review), iteration_seq, iteration_tz (IANA zone where its days start), issue_seq |
| 5 | `team_members` | team_id, user_id, role (`owner`/`member`). The team creator is `owner`. |

`platform_admin` is `users.is_platform_admin`, not a member row. So a user can be platform admin **and** a workspace role at once.

## Planning (4)
| # | Table | Key columns |
|---|---|---|
| 6 | `projects` | team_id, slug_id (12 hex, unique, public), name, description, icon, color, status, health, priority, start_date, target_date, sort_order |
| 6b | `project_members` | project_id, user_id, role (`lead`/`member`). Lead is set by the team owner. |
| 7 | `milestones` | project_id, name, description, target_date, sort_order |
| 8 | `iterations` | team_id, number (per team, from `teams.iteration_seq`, never reused), name, goal, starts_on, ends_on (calendar days, inclusive, ends_on ≥ starts_on), closed_at, auto (made by the cadence) — unique (team, number). R84: never "cycles"; see [iterations.md](iterations.md) |

## Work (7)
| # | Table | Key columns |
|---|---|---|
| 9 | `issues` | team_id, project_id, milestone_id, iteration_id (one open iteration of its own team), number, identifier, task_seq (last task number, R79), title, description, status, priority (0–4), estimate, assignee_id, creator_id, due_date, sort_order, completed_at, canceled_at, archived_at |
| 10 | `tasks` | issue_id, number (per issue, from `issues.task_seq`), identifier (`ENG-12.3`), title, description, status, estimate, assignee_id, sort_order, source (`human`/`agent`), agent_id (→ users, the agent) |
| 11 | `labels` | workspace_id, team_id (null = workspace label), name, color. A team label (R83) only goes on its team's issues; one name per team (its labels + workspace labels) |
| 12 | `issue_labels` | issue_id, label_id (composite PK, no timestamps) |
| 13 | `issue_relations` | issue_id, related_issue_id, type (`blocks`/`related`/`duplicate`), creator_id |
| 14 | `comments` | issue_id, parent_id (thread), author_id (a person or an agent), body, edited_at |
| 15 | `attachments` | issue_id, task_id (→ tasks, optional), uploader_id, filename, path (folder upload), content_type, size, sha256 (of the bytes, R78), object_key (MinIO, content-addressed `{ws}/blobs/{sha256}`) |

## People and UI (4)
| # | Table | Key columns |
|---|---|---|
| 16 | `views` | workspace_id, owner_id, name, team_id, project_id, filters (JSON), layout (`list`/`board`), group_by, order_by, shared |
| 17 | `favorites` | user_id, workspace_id, target_type (`issue`/`project`/`view`/`team`/`iteration`), target_id, sort_order |
| 18 | `notifications` | workspace_id, user_id (recipient), type, actor_user_id (person or agent), issue_id, project_id, title, body, read_at, snoozed_until, archived_at |
| 19 | `issue_subscriptions` | issue_id, user_id (composite PK). Creator, assignee and commenters are auto-subscribed. |

## Platform (3)
| # | Table | Key columns |
|---|---|---|
| 20 | `activity_log` | **id bigserial = sync_id**, workspace_id, actor_user_id (person or agent), entity_type, entity_id, action (`created`/`updated`/`deleted`), changes (JSON). Issue history + realtime delta feed. |
| 21 | `artifacts` | workspace_id, team_id, project_id, issue_id, task_id, agent_id (→ users), kind, title, content_type, size, object_key (MinIO), visibility (`team`/`project`). Never public. |

## Knowledge and settings (2, U4)
| # | Table | Key columns |
|---|---|---|
| 23 | `repositories` | workspace_id, team_id, provider (`github`/`local`), full_name (unique per workspace+provider), installation_id, default_branch, local_path, status (`pending`/`indexing`/`ready`/`error`), status_detail, head_sha, indexed_at, created_by |
| 24 | `workspace_secrets` | workspace_id, kind (`openai_api_key`/`github_app`, unique per workspace), ciphertext (Fernet, `SECRETS_KEY`), hint, updated_by. Never returned by the API. |

## Agent chats (3, R82; migration `c845e4efef6e`)
Private to `user_id`: no other person sees them, admins included. Hidden when NON_AGENTIC=TRUE.
| # | Table | Key columns |
|---|---|---|
| 25 | `agent_chats` | workspace_id, user_id (owner), number (per owner + workspace, unique, the URL id), title, title_set, agent_key, pinned, pin_order, issue_id / task_id (SET NULL), scope (JSON: team_id, project_id, iteration_id), model, effort, skills (JSON keys), approval (`ask`/`auto`), last_run_id (oce-svc run) |
| 26 | `agent_chat_messages` | chat_id (CASCADE), role (`user`/`agent`/`error`), text, run_id. No `updated_at`. An empty agent row is filled from its run when it ends. |
| 27 | `agent_chat_attachments` | workspace_id, user_id, chat_id (CASCADE, null until sent), message_id (SET NULL), filename, content_type, size, sha256, object_key (same `{ws}/blobs/{sha256}` store as `attachments`). Not indexed into search. |

## Enums
- Status: `Backlog, Ready, InProgress, Waiting, Hold, Done, Canceled` (fixed for every team; Hold added by R85). A new issue always starts in `Backlog`.
- Priority: `0 none, 1 urgent, 2 high, 3 medium, 4 low` (Linear).
- Estimate scales: exponential, fibonacci, linear, tshirt (stored as numbers), not_used.
- Project status: backlog, planned, in_progress, paused, completed, canceled. Health: on_track, at_risk, off_track.
