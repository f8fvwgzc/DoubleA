import { isClosed, STATUSES, type Issue } from "~/api/types";
import { daysBetween, localYmd, weekStart, type Ymd } from "../calendar/dates";
import { isDone } from "../reports/stats";

const DAY_MS = 86_400_000;
const time = (iso?: string | null) => (iso ? Date.parse(iso) || 0 : 0);
/** Newest first, by instant (not by string, so any offset format sorts right). */
const desc = (a?: string | null, b?: string | null) => time(b) - time(a);

export type RetroData = {
  completed: Issue[];
  /** Completed issues by week of `completed_at` (Monday, local day), newest week first. */
  weeks: { start: Ymd; issues: Issue[] }[];
  /** Latest cancellation first (canceled_at; issues canceled before work-svc kept it come last, newest number first). */
  canceled: Issue[];
  /** Open and past the due date, most overdue first. */
  slipped: Issue[];
  /** Waiting or Hold: open but not moving. */
  parked: Issue[];
  /** Days from created to done; null when nothing is done. */
  median: number | null;
  average: number | null;
  /** Done on or before the due date, among done issues that had one. */
  onTime: { n: number; of: number };
  /** Done per week, from the week of the first issue to this week. */
  throughput: number | null;
};

function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = xs.toSorted((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

/** Everything the read-only retrospective shows, computed from the project's issues in memory. */
export function retro(issues: Issue[], today: Ymd = localYmd()): RetroData {
  const completed = issues.filter(isDone).toSorted((a, b) => desc(a.completed_at, b.completed_at));
  const weeks: RetroData["weeks"] = [];
  for (const i of completed) {
    const start = weekStart(localYmd(i.completed_at!));
    const last = weeks.at(-1);
    if (last?.start === start) last.issues.push(i);
    else weeks.push({ start, issues: [i] });
  }
  const cycle = completed.map((i) =>
    Math.max(0, (Date.parse(i.completed_at!) - Date.parse(i.created_at)) / DAY_MS),
  );
  const due = completed.filter((i) => i.due_date);
  const firstDay = issues.reduce<Ymd | null>((min, i) => {
    const d = localYmd(i.created_at);
    return min === null || d < min ? d : min;
  }, null);
  const spanWeeks = firstDay ? Math.floor(daysBetween(weekStart(firstDay), weekStart(today)) / 7) + 1 : 0;
  return {
    completed,
    weeks,
    // Newest issue first. Not by updated_at: a drag on the board (sort_order) changes it.
    canceled: issues
      .filter((i) => i.status === "Canceled")
      .toSorted((a, b) => (b.canceled_at ?? "").localeCompare(a.canceled_at ?? "") || b.number - a.number),
    slipped: issues
      .filter((i) => !isClosed(i.status) && i.due_date && i.due_date.slice(0, 10) < today)
      .toSorted((a, b) => a.due_date!.localeCompare(b.due_date!)),
    parked: issues
      .filter((i) => i.status === "Waiting" || i.status === "Hold")
      .toSorted(
        (a, b) => STATUSES.indexOf(a.status) - STATUSES.indexOf(b.status) || desc(a.updated_at, b.updated_at),
      ),
    median: median(cycle),
    average: cycle.length ? cycle.reduce((a, b) => a + b, 0) / cycle.length : null,
    onTime: {
      n: due.filter((i) => localYmd(i.completed_at!) <= i.due_date!.slice(0, 10)).length,
      of: due.length,
    },
    throughput: spanWeeks > 0 ? completed.length / spanWeeks : null,
  };
}
