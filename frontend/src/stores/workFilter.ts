import { createMemo } from "solid-js";
import { createStore } from "zustand/vanilla";
import { emptyFilter, sameFilter, type WorkFilter } from "~/lib/workFilter";
import type { WorkLayout } from "./prefs";
import { select } from "./solid";

/**
 * Unsaved work-board changes (R85), one draft per scope ("project:<id>", "view:<id>": `workScope` in
 * lib/workFilter): the filter, and for a saved view its layout (All issues keeps its layout in prefs).
 * Kept for the session, not on disk: coming back to a board finds its changes, a reload starts from the
 * view as saved. A draft equal to what it starts from is dropped.
 */
type Drafts = Record<string, WorkFilter>;
type Layouts = Record<string, WorkLayout>;
export const workFilterStore = createStore<{ drafts: Drafts; layouts: Layouts }>()(() => ({
  drafts: {},
  layouts: {},
}));

const without = <T>(d: Record<string, T>, scope: string): Record<string, T> => {
  if (!(scope in d)) return d;
  const next = { ...d };
  delete next[scope];
  return next;
};

/**
 * Forget a scope's drafts, filter and layout: it shows the view as saved again (Reset, Save, and the
 * source view after "Save as new view").
 */
export const clearWorkFilter = (scope: string) =>
  workFilterStore.setState((s) => ({ drafts: without(s.drafts, scope), layouts: without(s.layouts, scope) }));

/** A saved view's layout: its draft, else `saved`. Picking the saved layout again drops the draft. */
export function useLayoutDraft(
  scope: () => string,
  saved: () => WorkLayout,
): [() => WorkLayout, (l: WorkLayout) => void] {
  const layouts = select(workFilterStore, (s) => s.layouts);
  const set = (l: WorkLayout) => {
    const key = scope();
    workFilterStore.setState((s) => ({
      layouts: l === saved() ? without(s.layouts, key) : { ...s.layouts, [key]: l },
    }));
  };
  return [() => layouts()[scope()] ?? saved(), set];
}

/**
 * The scope's filter: its draft, else `initial` (a view's saved filters; empty by default).
 * Returns [getter, setter, reset to initial]. The getter only changes when the filter really does.
 */
export function useWorkFilter(
  scope: () => string,
  initial?: () => WorkFilter,
): [() => WorkFilter, (f: WorkFilter) => void, () => void] {
  const drafts = select(workFilterStore, (s) => s.drafts);
  const start = () => initial?.() ?? emptyFilter();
  const value = createMemo(() => drafts()[scope()] ?? start(), undefined, { equals: sameFilter });
  const set = (f: WorkFilter) => {
    const key = scope();
    const same = sameFilter(f, start());
    workFilterStore.setState((s) => ({ drafts: same ? without(s.drafts, key) : { ...s.drafts, [key]: f } }));
  };
  return [value, set, () => clearWorkFilter(scope())];
}
