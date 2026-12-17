import { STATUSES, type Issue, type Status } from "~/api/types";

/**
 * Board and list columns (R85): every status, always in workflow order, empty ones too.
 * Kept in this folder with the other data helpers, so the R52 board API can replace them later.
 */
export const BOARD_STATUSES: Status[] = STATUSES;

/** Manual order: `sort_order` ascending; on a tie (new issues all start at 0) the newest first. */
export const byOrder = (a: Issue, b: Issue) =>
  a.sort_order - b.sort_order || b.created_at.localeCompare(a.created_at);

/** One sorted list per status. Issues with a status this build does not know are left out. */
export function groupByStatus(issues: Issue[]): Record<Status, Issue[]> {
  const groups = Object.fromEntries(BOARD_STATUSES.map((s) => [s, [] as Issue[]])) as Record<Status, Issue[]>;
  for (const issue of issues) groups[issue.status]?.push(issue);
  for (const s of BOARD_STATUSES) groups[s].sort(byOrder);
  return groups;
}

/** Fractional order between two neighbours: none -> 0, top -> next - 1, bottom -> prev + 1, else midpoint. */
export function between(prev?: number, next?: number): number {
  if (prev === undefined && next === undefined) return 0;
  if (prev === undefined) return next! - 1;
  if (next === undefined) return prev + 1;
  return (prev + next) / 2;
}
