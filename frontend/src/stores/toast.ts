import { createStore } from "zustand/vanilla";
import { select } from "./solid";

/**
 * Toasts (R63): one zustand queue, rendered by custom/feedback/Toaster. Call from anywhere, even outside
 * components: `toast("Saved")`, `toast.error(e.message)`, `toast.promise(p, { loading, success, error })`.
 */
export type ToastKind = "ok" | "error" | "info" | "loading";
export type ToastAction = { label: string; run: () => void };
export type Toast = {
  id: number;
  text: string;
  description?: string;
  kind: ToastKind;
  duration: number; // ms; 0 = stays until dismissed
  action?: ToastAction;
};
export type ToastOptions = Partial<Pick<Toast, "description" | "duration" | "action">> & { id?: number };

const MAX = 4;
const DURATION: Record<ToastKind, number> = { ok: 4000, info: 4000, error: 7000, loading: 0 };

export const toastStore = createStore<{ toasts: Toast[] }>()(() => ({ toasts: [] }));
let seq = 0;

/** Show (or, with `opts.id`, replace) a toast. Returns its id. */
function show(text: string, kind: ToastKind = "ok", opts: ToastOptions = {}): number {
  const id = opts.id ?? ++seq;
  const t: Toast = { id, text, kind, duration: opts.duration ?? DURATION[kind], ...opts };
  toastStore.setState((s) => {
    const rest = s.toasts.filter((x) => x.id !== id);
    return { toasts: [...rest, t].slice(-MAX) };
  });
  return id;
}

export function dismiss(id?: number) {
  toastStore.setState((s) => ({ toasts: id === undefined ? [] : s.toasts.filter((x) => x.id !== id) }));
}

type PromiseText<T> = {
  loading: string;
  success: string | ((v: T) => string);
  error: string | ((e: unknown) => string);
};

/** `toast(text, kind?)` keeps the old ui/sonner call shape; the helpers below are the richer API. */
export const toast = Object.assign(show, {
  success: (text: string, opts?: ToastOptions) => show(text, "ok", opts),
  error: (text: string, opts?: ToastOptions) => show(text, "error", opts),
  info: (text: string, opts?: ToastOptions) => show(text, "info", opts),
  loading: (text: string, opts?: ToastOptions) => show(text, "loading", opts),
  dismiss,
  /** Loading toast that turns into success or error when `p` settles. Returns `p`. */
  promise<T>(p: Promise<T>, m: PromiseText<T>): Promise<T> {
    const id = show(m.loading, "loading");
    p.then(
      (v) => show(typeof m.success === "function" ? m.success(v) : m.success, "ok", { id }),
      (e: unknown) => show(typeof m.error === "function" ? m.error(e) : m.error, "error", { id }),
    );
    return p;
  },
});

/** Reactive list for the Toaster. */
export const toasts = select(toastStore, (s) => s.toasts);
