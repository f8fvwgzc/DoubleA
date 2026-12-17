import { createSignal, getOwner, onCleanup, type Accessor } from "solid-js";
import { createStore, reconcile, type Store } from "solid-js/store";
import type { StoreApi } from "zustand/vanilla";

/*
 * zustand (vanilla) → Solid. Stores live at module scope for the app's lifetime; a subscription made
 * inside a component is removed with it. Actions live as module functions, never inside the state.
 */
const bind = (unsub: () => void) => void (getOwner() && onCleanup(unsub));

/**
 * The whole state as a read-only Solid store: `prefs.columns.estimate` tracks only that leaf.
 * Cloned, so Solid never mutates (or tags) zustand's immutable snapshots. For small, nested state.
 */
export function toSolid<T extends object>(api: StoreApi<T>): Store<T> {
  const [state, set] = createStore<T>(structuredClone(api.getState()));
  bind(api.subscribe((next) => set(reconcile(structuredClone(next)))));
  return state;
}

/** One slice as a signal: dependents rerun only when `equals` says it changed. For hot or large state. */
export function select<T, U>(
  api: StoreApi<T>,
  pick: (s: T) => U,
  equals: (a: U, b: U) => boolean = Object.is,
): Accessor<U> {
  const [value, set] = createSignal(pick(api.getState()), { equals });
  bind(api.subscribe((s) => set(() => pick(s))));
  return value;
}
