# Plan — R85 path routes, project tabs and a Linear-style work board

Requirement: [R85](../../inception/requirements.md). Spec: [frontend](../../../specs/frontend.md) ("Path, not query",
"Project page and work board"), [board-list](../../../specs/board-list.md) §9 (the R52 board API this will move to).

## Decisions
- A place you navigate to is a path segment with its own route; a task is `/issue/ENG-12/task/ENG-12.3`. Only the
  `?run=` drawer overlay (its owner asked the user) and the search text (`/search?q=`) stay in the query.
- Statuses everywhere, in this order: Backlog, Ready, In Progress, Wait (`Waiting`), Hold, Done, Canceled. New
  status Hold. Issues always start in Backlog: `IssueCreate` has no status; only the Backlog column or group has "+".
- Interim board data: the flat issue cache, a drop PATCHes `status` / `sort_order` (R52 `move_issues` later).
- Saved views are work-svc views with `project_id`; unsaved filter and layout changes are a session draft per scope.

## Steps
- [x] R85 in requirements.md; work-svc status Hold, `IssueCreate` without status, SDK regenerated
- [x] Agent page `/agent`, `/agent/:convoId`; old `/agents…` links redirect
- [x] Project layout and tabs as routes: Overview, Work board (open count), Calendar `/calendar/:month?`, Reports,
      Retrospective; old or renamed project links redirect keeping the sub-path
- [x] Kanban board and status list: all 7 statuses, drag and drop within and between columns
      (pragmatic-drag-and-drop), drop line, read-only without dragging, status picker for keyboard users
- [x] Filters like Linear (status, priority, assignee, labels, milestone, iteration, text), one chip per field
- [x] Saved views: All issues + project views at `/work/view/:viewId`, Add view (name, description, share, a
      summary of what it saves), Save, Save as new view, Reset, edit, share, delete
- [x] Calendar (issues by due date, milestone and project target dates), Reports, Retrospective
- [x] New-issue dialog without a status (fixed Backlog chip); hotkey C on a project or team page creates there
- [x] Review fixes: view tabs keyed by id (toasts and focus survive), fewer PATCHes and one toast per drop,
      drop line of the first card, layout drafts per view, views / issues load errors with Retry, text filter
      matches the description like work-svc, focus follows a card moved by its status picker, NON_AGENTIC hides
      agent names in Reports, heading levels, label tooltip, Safari focus ring, loading text for screen readers,
      Japanese list separator
- [x] Team page tabs as paths (`/team/ENG/active`, `/team/ENG/backlog`), My issues `/my-issues/assigned|created`
- [ ] Remaining query params that are places, if any; `?run=` and `?task=` stay overlays by decision
- [x] work-svc: new issues at the top of Backlog (`sort_order` = min − 1) so cards stop tying at 0
- [x] work-svc: `canceled_at` in `IssueOut`; the Retrospective then shows and sorts canceled issues by it
- [ ] work-svc: "none" values in `IssueFilter` (no assignee / labels / milestone / iteration), then the filters
- [x] Auto-scroll while dragging (`@atlaskit/pragmatic-drag-and-drop-auto-scroll`: needs the user's OK to install)
- [ ] Swap the interim board data for the R52 board API (`move_issues`)
- [ ] Check every tab on :5173 (NON_AGENTIC first), light and dark, en and ja
