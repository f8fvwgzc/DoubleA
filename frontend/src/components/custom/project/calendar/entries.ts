import { isTemp } from "~/api/cache";
import { PRIORITIES, STATUSES, type Issue, type Project } from "~/api/types";
import type { Ymd } from "./dates";

/** One thing shown on a calendar day: an issue due that day, a milestone target or the project target. */
export type CalEntry =
  | { kind: "target"; key: string; name: string }
  | { kind: "milestone"; key: string; name: string }
  | { kind: "issue"; key: string; issue: Issue };

const statusRank = (i: Issue) => STATUSES.indexOf(i.status);
const priorityRank = (i: Issue) => (PRIORITIES as readonly number[]).indexOf(i.priority);

/** Board order inside a day: status, then priority (urgent first), then issue number. */
const byBoardOrder = (a: Issue, b: Issue) =>
  statusRank(a) - statusRank(b) || priorityRank(a) - priorityRank(b) || a.number - b.number;

/** Calendar entries by day ("YYYY-MM-DD"): project target first, then milestones, then issues. */
export function entriesByDay(project: Project, issues: Issue[]): Map<Ymd, CalEntry[]> {
  const days = new Map<Ymd, CalEntry[]>();
  const add = (day: string | null | undefined, e: CalEntry) => {
    if (!day) return;
    const key = day.slice(0, 10);
    const list = days.get(key);
    if (list) list.push(e);
    else days.set(key, [e]);
  };
  add(project.target_date, { kind: "target", key: `target-${project.id}`, name: project.name });
  for (const m of project.milestones) {
    add(m.target_date, { kind: "milestone", key: `milestone-${m.id}`, name: m.name });
  }
  const dated = issues.filter((i) => i.due_date && !isTemp(i.id)).toSorted(byBoardOrder);
  for (const i of dated) add(i.due_date, { kind: "issue", key: i.id, issue: i });
  return days;
}

/** How many issues are due inside the month ("YYYY-MM"). */
export const dueInMonth = (issues: Issue[], ym: string) =>
  issues.filter((i) => i.due_date?.startsWith(ym)).length;
