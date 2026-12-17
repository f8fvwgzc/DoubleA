import { onMount } from "solid-js";

/**
 * Focus follows a card moved with its status picker, so keyboard and screen-reader users keep their place:
 * the picker marks the issue (`followMove`), and the card or row that mounts for it in its new column or
 * group focuses its link (`useFollowFocus`). Kobalte hands focus back to the old trigger in a timeout after
 * the menu closes; that trigger is gone with the old card, so ours runs after it, and only while focus is
 * lost (on <body>). A mark nobody takes (the card is filtered out, or its group is folded) expires.
 */
let mark: { id: string; at: number } | undefined;
const TTL_MS = 2000;

export const followMove = (id: string) => {
  mark = { id, at: Date.now() };
};

/** In a card or row: when it mounts for the marked issue, focus `target` (its link). */
export function useFollowFocus(id: () => string, target: () => HTMLElement | null | undefined) {
  onMount(() => {
    const m = mark;
    if (!m || m.id !== id() || Date.now() - m.at > TTL_MS) return;
    mark = undefined;
    setTimeout(() => {
      const el = target();
      const active = document.activeElement;
      if (el?.isConnected && (!active || active === document.body)) el.focus();
    });
  });
}
