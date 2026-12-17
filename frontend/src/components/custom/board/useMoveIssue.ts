import { isTemp } from "~/api/cache";
import { useUpdateIssue } from "~/api/mutations/issues";
import type { Issue, IssuePatch, Status } from "~/api/types";

/**
 * Move an issue to a status and a place in its column. Goes through useUpdateIssue, so the card moves
 * at once and rolls back with a toast if the server refuses. Nothing is sent when nothing changes,
 * and a row still being created is left alone. The R52 `move_issues` call can replace this later.
 */
export function useMoveIssue(): (issue: Issue, to: { status: Status; sortOrder: number }) => void {
  const update = useUpdateIssue();
  return (issue, to) => {
    if (isTemp(issue.id)) return;
    const patch: IssuePatch = {};
    if (issue.status !== to.status) patch.status = to.status;
    if (issue.sort_order !== to.sortOrder) patch.sort_order = to.sortOrder;
    if (Object.keys(patch).length > 0) update.mutate({ id: issue.id, patch });
  };
}
