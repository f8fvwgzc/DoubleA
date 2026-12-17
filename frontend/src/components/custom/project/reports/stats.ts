import { isClosed, PRIORITIES, STATUSES, type Issue } from "~/api/types";
import { addDays, localYmd, weekStart, type Ymd } from "../calendar/dates";

type Status = Issue["status"];

/** Completed means Done: work-svc sets `completed_at` only for Done. */
export const isDone = (i: Issue) => i.status === "Done" && !!i.completed_at;

export type Totals = { all: number; open: number; done: number; completion: number };

/** Headline numbers. Completion = Done / (all − Canceled), like Linear's project progress. */
export function totals(issues: Issue[]): Totals {
  const done = issues.filter((i) => i.status === "Done").length;
  const canceled = issues.filter((i) => i.status === "Canceled").length;
  const counted = issues.length - canceled;
  return {
    all: issues.length,
    open: issues.filter((i) => !isClosed(i.status)).length,
    done,
    completion: counted > 0 ? done / counted : 0,
  };
}

const countBy = <K>(issues: Issue[], key: (i: Issue) => K) => {
  const m = new Map<K, number>();
  for (const i of issues) m.set(key(i), (m.get(key(i)) ?? 0) + 1);
  return m;
};

/** Every status in board order, zeros included. */
export function byStatus(issues: Issue[]): { status: Status; value: number }[] {
  const m = countBy(issues, (i) => i.status);
  return STATUSES.map((status) => ({ status, value: m.get(status) ?? 0 }));
}

/** Urgent, High, Medium, Low, No priority. */
export function byPriority(issues: Issue[]): { priority: number; value: number }[] {
  const m = countBy(issues, (i) => i.priority);
  return PRIORITIES.map((priority) => ({ priority, value: m.get(priority) ?? 0 }));
}

export type AssigneeRow =
  | { kind: "user"; id: string; value: number }
  | { kind: "others"; people: number; value: number }
  | { kind: "unassigned"; value: number };

/** The top `top` assignees by issue count, then everyone else folded into one row, then Unassigned. */
export function byAssignee(issues: Issue[], top = 8): AssigneeRow[] {
  const m = countBy(issues, (i) => i.assignee_id);
  const unassigned = m.get(null) ?? 0;
  m.delete(null);
  const ranked = [...m.entries()].toSorted((a, b) => b[1] - a[1]);
  const rows: AssigneeRow[] = ranked.slice(0, top).map(([id, value]) => ({ kind: "user", id: id!, value }));
  const rest = ranked.slice(top);
  if (rest.length)
    rows.push({ kind: "others", people: rest.length, value: rest.reduce((n, [, v]) => n + v, 0) });
  if (unassigned) rows.push({ kind: "unassigned", value: unassigned });
  return rows;
}

export type Week = { start: Ymd; created: number; completed: number };

/** Created and completed per week (Monday first, local days) for the last `n` weeks, oldest first. */
export function weekly(issues: Issue[], n = 12): Week[] {
  const last = weekStart(localYmd());
  const weeks: Week[] = Array.from({ length: n }, (_, k) => ({
    start: addDays(last, (k - n + 1) * 7),
    created: 0,
    completed: 0,
  }));
  const at = new Map(weeks.map((w, k) => [w.start, k]));
  const slot = (iso: string) => at.get(weekStart(localYmd(iso)));
  for (const i of issues) {
    const c = slot(i.created_at);
    if (c !== undefined) weeks[c].created++;
    const d = isDone(i) ? slot(i.completed_at!) : undefined;
    if (d !== undefined) weeks[d].completed++;
  }
  return weeks;
}
