import { createSignal, type JSX, type ParentProps } from "solid-js";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

const KEY = "doublea.chat.listWidth";
const MIN = 200;
const MAX = 480;
const DEFAULT = 272;
const STEP = 16;
const LIST_ID = "chat-list-panel";

const clamp = (n: number) => Math.min(MAX, Math.max(MIN, Math.round(n)));

function load(): number {
  try {
    const n = Number(localStorage.getItem(KEY));
    return n ? clamp(n) : DEFAULT;
  } catch {
    return DEFAULT; // storage blocked
  }
}

function store(n: number) {
  try {
    localStorage.setItem(KEY, String(n));
  } catch {
    // storage blocked: the width lasts for this visit only
  }
}

/**
 * The Agent page frame (R82): the chat list on the left, a resize handle, the chat on the right.
 * Below md the two take the full width in turn: the pane when `showPane`, else the list.
 * `data-chat-split` and `data-chat-pane` let the list's New chat button find the composer to focus.
 */
export function ChatSplit(props: ParentProps<{ list: JSX.Element; showPane: boolean }>) {
  const [width, setWidth] = createSignal(load());
  const [dragging, setDragging] = createSignal(false);
  let startX = 0;
  let startW = 0;
  const set = (n: number) => {
    setWidth(clamp(n));
    store(width());
  };
  const down = (e: PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    startX = e.clientX;
    startW = width();
    setDragging(true);
  };
  const move = (e: PointerEvent) => {
    if (dragging()) setWidth(clamp(startW + e.clientX - startX));
  };
  const up = (e: PointerEvent) => {
    if (!dragging()) return;
    const el = e.currentTarget as HTMLElement;
    if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
    setDragging(false);
    store(width());
  };
  const key = (e: KeyboardEvent) => {
    const to: Record<string, number> = {
      ArrowLeft: width() - STEP,
      ArrowRight: width() + STEP,
      Home: MIN,
      End: MAX,
    };
    if (!(e.key in to)) return;
    e.preventDefault();
    set(to[e.key]);
  };
  return (
    <div
      data-chat-split
      class={cn("flex h-full min-h-0", dragging() && "cursor-col-resize select-none")}
      style={{ "--chat-list-w": `${width()}px` }}
    >
      <aside
        id={LIST_ID}
        class={cn(
          "min-h-0 w-full shrink-0 flex-col md:flex md:w-(--chat-list-w)",
          props.showPane ? "hidden" : "flex",
        )}
      >
        {props.list}
      </aside>
      <div
        // APG window splitter: a focusable separator with a value, moved by pointer or arrow keys
        // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
        role="separator"
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        aria-orientation="vertical"
        aria-controls={LIST_ID}
        aria-valuenow={width()}
        aria-valuemin={MIN}
        aria-valuemax={MAX}
        aria-label={t("chat.list.resize")}
        title={t("chat.list.resize")}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={up}
        onDblClick={() => set(DEFAULT)}
        onKeyDown={key}
        class={cn(
          "relative hidden w-px shrink-0 cursor-col-resize bg-border outline-none md:block",
          "transition-[background-color] duration-150 motion-reduce:transition-none",
          "after:absolute after:inset-y-0 after:-right-1.5 after:-left-1.5 after:content-['']",
          "hover:bg-ring focus-visible:bg-ring focus-visible:ring-2 focus-visible:ring-ring/50",
          dragging() && "bg-ring",
        )}
      />
      <div data-chat-pane class={cn("min-w-0 flex-1 flex-col", props.showPane ? "flex" : "hidden md:flex")}>
        {props.children}
      </div>
    </div>
  );
}
