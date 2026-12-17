import { createEffect, onCleanup } from "solid-js";

/**
 * Where "New issue" without explicit defaults (hotkey C, the sidebar button) puts the issue, like Linear:
 * the page in view says so (a project page: that project and its team; a team page: that team).
 * Not reactive and not saved: `openNewIssue` reads it once when the dialog opens. The last page to set it
 * wins, and a page clears only its own (route changes can mount the next page before the last one goes).
 */
export type NewIssueScope = { projectId?: string; teamId?: string };

let current: { owner: symbol; scope: NewIssueScope } | undefined;

/** The defaults of the page in view, if it set any. */
export const newIssueScope = (): NewIssueScope | undefined => current?.scope;

/** In a page: while it is mounted, `scope()` (tracked, so it follows the route) is the new-issue default. */
export function useNewIssueScope(scope: () => NewIssueScope | undefined) {
  const owner = Symbol("newIssueScope");
  createEffect(() => {
    const s = scope();
    if (s) current = { owner, scope: s };
    else if (current?.owner === owner) current = undefined;
  });
  onCleanup(() => {
    if (current?.owner === owner) current = undefined;
  });
}
