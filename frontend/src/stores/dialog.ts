import { createEffect, createRoot, on } from "solid-js";
import { createStore } from "zustand/vanilla";
import { identity } from "./auth";
import { select } from "./solid";

/**
 * App dialogs (R63): `await confirm({...})` instead of window.confirm, rendered by
 * custom/feedback/DialogHost with the shadcn dialog. One at a time; later requests wait in a queue.
 */
export type DialogRequest = {
  id: number;
  kind: "confirm" | "alert";
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
  resolve: (ok: boolean) => void;
};
type Ask = Omit<DialogRequest, "id" | "kind" | "resolve">;

export const dialogStore = createStore<{ queue: DialogRequest[] }>()(() => ({ queue: [] }));
let seq = 0;

function open(kind: DialogRequest["kind"], ask: Ask): Promise<boolean> {
  return new Promise((resolve) => {
    const req: DialogRequest = { ...ask, id: ++seq, kind, resolve };
    dialogStore.setState((s) => ({ queue: [...s.queue, req] }));
  });
}

/** Ask the user to confirm. Resolves true on confirm; false on cancel, Escape or outside click. */
export const confirm = (ask: Ask) => open("confirm", ask);
/** Tell the user something; resolves when closed. */
export const alert = (ask: Ask) => open("alert", ask).then(() => undefined);

/** Close the front dialog with an answer. */
export function settle(ok: boolean) {
  const [head, ...rest] = dialogStore.getState().queue;
  if (!head) return;
  dialogStore.setState({ queue: rest });
  head.resolve(ok);
}

/** Close every dialog, answering false (cancel) to each. */
export function cancelAll() {
  const { queue } = dialogStore.getState();
  if (!queue.length) return;
  dialogStore.setState({ queue: [] });
  for (const r of queue) r.resolve(false);
}

// Sign-out, expiry or a role/workspace switch (also from another tab): a pending ask belongs to the old
// session, and confirming it must never run the action as the new one.
createRoot(() => createEffect(on(identity, cancelAll, { defer: true })));

/** The dialog to show now (front of the queue), or undefined. */
export const currentDialog = select(dialogStore, (s) => s.queue[0]);
