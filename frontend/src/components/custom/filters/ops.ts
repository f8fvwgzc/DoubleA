import type { Status } from "~/api/types";
import type { WorkFilter } from "~/lib/workFilter";

/** The filter fields, in menu and chip order. Values are handled as strings (priority "2" ↔ 2). */
export type FieldKey = "status" | "priority" | "assignee_ids" | "label_ids" | "milestone_id" | "iteration_id";
export const FIELD_KEYS: readonly FieldKey[] = [
  "status",
  "priority",
  "assignee_ids",
  "label_ids",
  "milestone_id",
  "iteration_id",
];
/** Milestone and iteration take one value; the others any number ("is any of"). */
export const isMulti = (key: FieldKey) => key !== "milestone_id" && key !== "iteration_id";

/** The field's chosen values, as strings. */
export function valuesOf(f: WorkFilter, key: FieldKey): string[] {
  switch (key) {
    case "priority":
      return f.priority.map(String);
    case "milestone_id":
    case "iteration_id": {
      const v = f[key];
      return v ? [v] : [];
    }
    default:
      return f[key];
  }
}

/** The filter with the field set to `values` (empty clears it). */
export function withValues(f: WorkFilter, key: FieldKey, values: string[]): WorkFilter {
  switch (key) {
    case "status":
      return { ...f, status: values as Status[] };
    case "priority":
      return { ...f, priority: values.map(Number) };
    case "assignee_ids":
    case "label_ids":
      return { ...f, [key]: values };
    default:
      return { ...f, [key]: values[0] ?? null };
  }
}

/** A value checked or unchecked: added to (or removed from) a multi field; set or cleared on a single one. */
export function toggled(f: WorkFilter, key: FieldKey, value: string, on: boolean): WorkFilter {
  const rest = valuesOf(f, key).filter((v) => v !== value);
  if (!isMulti(key)) return withValues(f, key, on ? [value] : []);
  return withValues(f, key, on ? [...rest, value] : rest);
}
