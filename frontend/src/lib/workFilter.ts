import { PRIORITIES, STATUSES, type Issue, type IssueFilter, type Status } from "~/api/types";

/**
 * The work board's filter (R85), like Linear's: every field that is set narrows the issues, and the
 * values inside one field are "any of". A saved view stores it as the SDK's IssueFilter; the page keeps
 * an unsaved draft per scope in `stores/workFilter`.
 */
export type WorkFilter = {
  status: Status[];
  priority: number[];
  assignee_ids: string[];
  label_ids: string[];
  milestone_id: string | null;
  iteration_id: string | null;
  q: string;
};

export const emptyFilter = (): WorkFilter => ({
  status: [],
  priority: [],
  assignee_ids: [],
  label_ids: [],
  milestone_id: null,
  iteration_id: null,
  q: "",
});

/**
 * Draft scope of a project's work board: "project:<id>" for All issues, "view:<id>" for a saved view.
 * Also the key of the board/list layout in prefs (`layoutOf`, `setLayout`).
 */
export const workScope = (projectId: string, viewId?: string | null) =>
  viewId ? `view:${viewId}` : `project:${projectId}`;

const sameSet = <T>(a: readonly T[], b: readonly T[]) => {
  const x = new Set(a);
  const y = new Set(b);
  return x.size === y.size && [...x].every((v) => y.has(v));
};

/** Same filter, whatever the order of the values (and surrounding spaces in the text). */
export const sameFilter = (a: WorkFilter, b: WorkFilter) =>
  sameSet(a.status, b.status) &&
  sameSet(a.priority, b.priority) &&
  sameSet(a.assignee_ids, b.assignee_ids) &&
  sameSet(a.label_ids, b.label_ids) &&
  a.milestone_id === b.milestone_id &&
  a.iteration_id === b.iteration_id &&
  a.q.trim() === b.q.trim();

export const isEmptyFilter = (f: WorkFilter) => sameFilter(f, emptyFilter());

/**
 * The issues the filter keeps, in their order. Pure. Text matches the identifier, title or description, any
 * case (like work-svc's `apply_filter` for `IssueFilter.q`, so a saved view keeps the same issues through
 * the API); labels match when the issue has any of them; an assignee filter never keeps unassigned issues.
 */
export function applyFilter(issues: Issue[], f: WorkFilter): Issue[] {
  if (isEmptyFilter(f)) return issues;
  const status = new Set<string>(f.status);
  const priority = new Set(f.priority);
  const who = new Set(f.assignee_ids);
  const labels = new Set(f.label_ids);
  const q = f.q.trim().toLowerCase();
  const text = (i: Issue) =>
    i.identifier.toLowerCase().includes(q) ||
    i.title.toLowerCase().includes(q) ||
    (i.description ?? "").toLowerCase().includes(q);
  return issues.filter(
    (i) =>
      (!status.size || status.has(i.status)) &&
      (!priority.size || priority.has(i.priority)) &&
      (!who.size || (i.assignee_id != null && who.has(i.assignee_id))) &&
      (!labels.size || i.labels.some((l) => labels.has(l.id))) &&
      (!f.milestone_id || i.milestone_id === f.milestone_id) &&
      (!f.iteration_id || i.iteration_id === f.iteration_id) &&
      (!q || text(i)),
  );
}

/** The filter as a view saves it (`ViewIn.filters`). Team and project live on the view itself. */
export const toViewFilters = (f: WorkFilter): IssueFilter => ({
  status: [...f.status],
  priority: [...f.priority],
  assignee_ids: [...f.assignee_ids],
  label_ids: [...f.label_ids],
  milestone_id: f.milestone_id,
  iteration_id: f.iteration_id,
  q: f.q.trim() || null,
});

const isStatus = (v: unknown): v is Status => STATUSES.includes(v as Status);
const isPriority = (v: unknown): v is number => (PRIORITIES as readonly unknown[]).includes(v);
const isId = (v: unknown): v is string => typeof v === "string" && v.length > 0;
const listOf = <T>(v: unknown, ok: (x: unknown) => x is T): T[] =>
  Array.isArray(v) ? [...new Set(v.filter(ok))] : [];

/**
 * A view's saved filters (`ViewOut.filters`, any JSON) as a WorkFilter. Tolerant: a missing or malformed
 * field, an unknown status or priority, reads as "not set" instead of breaking the board.
 */
export function fromViewFilters(x: unknown): WorkFilter {
  const r = x && typeof x === "object" && !Array.isArray(x) ? (x as Record<string, unknown>) : {};
  return {
    status: listOf(r.status, isStatus),
    priority: listOf(r.priority, isPriority),
    assignee_ids: listOf(r.assignee_ids, isId),
    label_ids: listOf(r.label_ids, isId),
    milestone_id: isId(r.milestone_id) ? r.milestone_id : null,
    iteration_id: isId(r.iteration_id) ? r.iteration_id : null,
    q: typeof r.q === "string" ? r.q : "",
  };
}
