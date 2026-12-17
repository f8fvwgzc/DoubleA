import { onCleanup } from "solid-js";

/**
 * An open modal. Kobalte Dialogs set role=dialog but no aria-modal (they are modal by default);
 * Kobalte popovers also use role=dialog, but sit in a [data-popper-positioner] and are not modal.
 */
const MODAL =
  "[role=dialog][aria-modal=true], [role=alertdialog], [role=dialog]:not([data-popper-positioner] > *)";

/**
 * Single-key shortcuts like Linear ("c" = new issue). Ignored while typing in a field or an IME,
 * when something already handled the key, and while a modal dialog is open.
 */
export function useHotkeys(map: Record<string, (e: KeyboardEvent) => void>) {
  const onKey = (e: KeyboardEvent) => {
    const t = e.target as HTMLElement;
    if (e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)) return;
    if (document.querySelector(MODAL)) return;
    const fn = map[e.key.toLowerCase()];
    if (fn) {
      e.preventDefault();
      fn(e);
    }
  };
  window.addEventListener("keydown", onKey);
  onCleanup(() => window.removeEventListener("keydown", onKey));
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);

/** The modifier shown in hotkey hints: "⌘" on Apple devices, "Ctrl" elsewhere. */
export const modKey = () => (isMac ? "⌘" : "Ctrl");

/** ⌘/Ctrl + Enter, but not while an IME is composing (Japanese input confirms with Enter). */
export const isSubmitKey = (e: KeyboardEvent) =>
  (e.metaKey || e.ctrlKey) && e.key === "Enter" && !e.isComposing;
