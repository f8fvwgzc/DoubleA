import { createSignal, onCleanup } from "solid-js";
import { t } from "~/i18n";
import { chatStore } from "~/lib/chat/store";

const apple = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
/** The reorder modifier as people know it: "Option" on Apple keyboards, "Alt" elsewhere. */
export const altKeyName = () => (apple ? "Option" : "Alt");

/**
 * Ordering of the Pinned group (R82): native HTML5 drag and drop plus Alt+ArrowUp/Down. Dropping a
 * Recent chat on the group pins it at that spot. `dropAt` is the insertion index (0..pins) under the
 * pointer, for the drop line.
 */
export function createPinDnd(ws: () => string) {
  const [dragId, setDragId] = createSignal<string | null>(null);
  const [dropAt, setDropAt] = createSignal<number | null>(null);
  const [announce, setAnnounce] = createSignal("");
  const ids = () => chatStore.pinned(ws()).map((c) => c.id);
  let pending: ReturnType<typeof setTimeout> | undefined;
  let saying: ReturnType<typeof setTimeout> | undefined;
  /** Empty first, then the words: the same text twice ("Moved to position 2 of 3") is read again. */
  const say = (text: string) => {
    clearTimeout(saying);
    setAnnounce("");
    saying = setTimeout(() => setAnnounce(text), 50);
  };
  onCleanup(() => {
    clearTimeout(pending);
    clearTimeout(saying);
  });

  /** Pin `id` (when it is not yet) at insertion index `at` of the current pins. Only a saved chat pins. */
  const place = (id: string, at: number) => {
    const c = chatStore.get(id);
    if (c?.ws !== ws() || !c.serverId) return;
    const list = ids();
    const from = list.indexOf(id);
    const next = list.filter((x) => x !== id);
    const i = Math.max(0, Math.min(from >= 0 && from < at ? at - 1 : at, next.length));
    next.splice(i, 0, id);
    if (from < 0) chatStore.setPinned(id, true);
    chatStore.reorderPins(next);
    say(t("chat.list.moved", i + 1, next.length));
  };

  const start = (e: DragEvent, id: string) => {
    if (!e.dataTransfer || !chatStore.get(id)?.serverId) return;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", id); // Firefox starts no drag without data
    // Later than dragstart: changing the layout inside it (the drop zone appears) cancels the drag in Chrome.
    pending = setTimeout(() => setDragId(id));
  };
  const end = () => {
    clearTimeout(pending);
    setDragId(null);
    setDropAt(null);
  };
  /** dragover on the pinned row at `i`: drop before or after it, by the pointer's half. */
  const overRow = (e: DragEvent, i: number) => {
    if (!dragId()) return;
    e.preventDefault();
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setDropAt(e.clientY < r.top + r.height / 2 ? i : i + 1);
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
  };
  /** dragover on a fixed spot (the group label, the empty drop zone). */
  const overAt = (e: DragEvent, i: number) => {
    if (!dragId()) return;
    e.preventDefault();
    setDropAt(i);
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
  };
  /** dragover on the group itself: accept the drop; the rows and label set where. */
  const overGroup = (e: DragEvent) => {
    if (dragId()) e.preventDefault();
  };
  const leaveGroup = (e: DragEvent) => {
    if (!(e.currentTarget as Node).contains(e.relatedTarget as Node | null)) setDropAt(null);
  };
  const drop = (e: DragEvent) => {
    const id = dragId();
    const at = dropAt();
    if (!id) return;
    e.preventDefault();
    end();
    if (at !== null) place(id, at);
  };
  /** Alt+ArrowUp (-1) or Alt+ArrowDown (+1) on a pinned row. False (and said) when it is already at that end. */
  const step = (id: string, delta: -1 | 1) => {
    const list = ids();
    const from = list.indexOf(id);
    const to = from + delta;
    if (from < 0) return false;
    if (to < 0 || to >= list.length) {
      say(t(delta < 0 ? "chat.list.atFirst" : "chat.list.atLast"));
      return false;
    }
    place(id, delta > 0 ? to + 1 : to);
    return true;
  };

  return { dragId, dropAt, announce, start, end, overRow, overAt, overGroup, leaveGroup, drop, step };
}

export type PinDnd = ReturnType<typeof createPinDnd>;
