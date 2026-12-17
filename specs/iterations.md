# Iterations and team settings (R83, R84)

The planning period is an **Iteration** (never "cycle"). One team owns it; issues of that team join at most one.

## Data (work-svc, migration `iterations`)
| Table / columns | Meaning |
|---|---|
| `iterations`: team_id, number (per team, from `teams.iteration_seq`, never reused), name?, goal?, starts_on, ends_on (dates, inclusive), closed_at?, auto (made by the cadence) | one period |
| `issues.iteration_id` (→ iterations, SET NULL) | the issue's iteration |
| `teams.iteration_auto`, `iteration_weeks` (1-8), `iteration_anchor` (date, null = not configured), `iteration_ahead` (1-8 planned kept ahead), `iteration_rollover` (`next` / `backlog` / `review`), `iteration_seq`, `iteration_tz` (IANA zone, default UTC) | team cadence |
| `labels` (unchanged): team_id null = workspace label | labels |

State (computed from the team's today in `iteration_tz`, so a period starting today in Tokyo is current there): `planned` (starts after today), `current` (today inside), `awaiting_closure` (ended,
not closed), `closed`. Unfinished = issue status not Done/Canceled.

## Cadence (`app/utils/iteration_plan.py`, pure)
Fixed, never moved: started, awaiting and closed iterations, and planned ones made by hand ("Create period").
Automatic periods are contiguous, `weeks` long. The first starts the day after the latest fixed iteration ends, or
at the anchor if later; an anchor in the past advances whole periods until one contains today (that one is created
as the current iteration if there is none). Keep `ahead` planned iterations (hand-made ones count): planned
automatic ones are re-dated in order (they keep their number and issues), missing ones are created, empty extras
are deleted. Preview uses the same function without saving.

## Closing and rollover
At the end of an iteration a sweep (work-svc, every 10 min; row locks make several replicas safe) applies the
team's rollover: `next` moves unfinished issues to the next iteration and closes it; `backlog` clears their
iteration and closes it; `review` leaves it "Awaiting closure". "Review to close" (`POST /iterations/{id}/close`
with `destination`: `next`, `backlog` or an iteration id of the same team) does the same by hand.

## API (work-svc, tag `iterations` / `labels`)
| Endpoint | Cedar |
|---|---|
| `GET /teams/{id}/iterations` (with state, issue and done counts) | `team.read` |
| `POST /teams/{id}/iterations` (starts_on, ends_on, name?, goal?; no overlap, 409) | `team.update` |
| `PATCH /iterations/{id}`, `DELETE /iterations/{id}` (planned only), `POST /iterations/{id}/close` | `team.update` |
| `GET /teams/{id}/iteration-settings`, `PUT` (saves, then re-plans), `POST .../preview` (periods after change) | `team.read` / `team.update` |
| `GET /teams/{id}/labels` (team + workspace labels), `POST`, `PATCH /labels/{id}`, `DELETE /labels/{id}` | `team.read` / `team.update` |
Events: entity `iteration` (created/updated/deleted, closing carries `issues_moved`), `label`; moved issues are
pushed to context-svc as upserts. Graph: node `Iteration`, edges `IterationOf`, `IssueInIteration`.

## UI
Sidebar team row: a gear on hover/focus, only for the team owner and workspace admins → Team settings dialog
(Basic information, Members, Labels, Iterations; "View list" opens the page). Members: add workspace
members, switch Owner/Member, remove; a team always keeps one owner. `/team/ENG/iterations`: team switch, "Cadence and
rollover", "Create period"; tabs Current and planned / Past periods; Awaiting closure rows have "Review to close".
Issue properties get an Iteration picker (the team's current and planned iterations).
