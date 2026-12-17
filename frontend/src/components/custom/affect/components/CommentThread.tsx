/*
 * CommentThread – ported from affectUI "Comment Thread" (clean style).
 * Source: https://www.affectui.com/components/comment-thread
 *         https://github.com/flohoeller/affectui/blob/main/components/comment-thread-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createSignal, For, on, onCleanup, onMount, Show } from "solid-js";
import { ArrowUp, X } from "lucide-solid";
import { cn } from "~/lib/utils";
import { FOCUS, HAIRLINE, SURFACE } from "../tones";
import { Avatar } from "./Avatar";

export type ThreadAuthor = { name: string; /** Picture URL – initials when missing */ avatar?: string };

export type ThreadMessage = { id: string; author: ThreadAuthor; createdAt: Date | number; text: string };

export type CommentThreadProps = {
  /** Heading of the card, e.g. the issue it belongs to */
  title?: string;
  /** Starting messages – a new array from the parent replaces them */
  messages: ThreadMessage[];
  /** Who writes the replies */
  currentUser: ThreadAuthor;
  /** Called with every reply after it was added to the thread */
  onReply?: (text: string, message: ThreadMessage) => void;
  /** Shows a close button in the header */
  onClose?: () => void;
  placeholder?: string;
  class?: string;
};

/** 42s → "just now" · "5min ago" · "3h ago" · "2d ago" · "4mo ago" · "1y ago" */
export function ago(time: number, now: number) {
  const s = Math.max(0, Math.round((now - time) / 1000));
  if (s < 45) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d}d ago`;
  return d < 365 ? `${Math.round(d / 30)}mo ago` : `${Math.round(d / 365)}y ago`;
}

const count = new Intl.NumberFormat("en");
const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
/** Each message builds up piece by piece: name row, then text */
const IN = `animate-in fade-in slide-in-from-bottom-1 fill-mode-both duration-[420ms] ${EASE} motion-reduce:animate-none`;

/** One issue comment with its replies: a card with the heading on top and the reply field as its last row */
export function CommentThread(props: CommentThreadProps) {
  const [messages, setMessages] = createSignal(props.messages);
  const given = () => props.messages;
  createEffect(on(given, (m) => setMessages(m), { defer: true }));
  const n = () => messages().length;
  const [draft, setDraft] = createSignal("");
  const [now, setNow] = createSignal(Date.now());
  const [smooth, setSmooth] = createSignal(false);
  let list!: HTMLDivElement;
  let morph!: HTMLDivElement;

  onMount(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 30_000);
    // Only the conversation glides to its new height – the reply row below always stays in view
    const sync = () => (morph.style.height = `${list.offsetHeight}px`);
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(list);
    // Transitions switch on after the first measurement, so the first render doesn't animate
    const frame = requestAnimationFrame(() => setSmooth(true));
    onCleanup(() => {
      window.clearInterval(tick);
      ro.disconnect();
      cancelAnimationFrame(frame);
    });
  });

  // Follow the conversation as it grows
  createEffect(on(n, () => list.scrollTo({ top: list.scrollHeight, behavior: "smooth" }), { defer: true }));

  const send = () => {
    const text = draft().trim();
    if (!text) return;
    const message = { id: `m-${Date.now()}`, author: props.currentUser, createdAt: Date.now(), text };
    setDraft("");
    setNow(Date.now());
    setMessages((m) => [...m, message]);
    props.onReply?.(text, message);
  };

  const title = () => props.title ?? "Comment";

  return (
    <section
      aria-label={title()}
      class={cn(
        "flex w-full max-w-[420px] flex-col overflow-hidden text-[13px] leading-5",
        SURFACE,
        props.class,
      )}
    >
      <header class={cn("flex min-h-12 items-center gap-2 border-b-[0.5px] py-2.5 pr-2.5 pl-4", HAIRLINE)}>
        <h3 class="line-clamp-2 min-w-0 font-medium [overflow-wrap:anywhere]" title={title()} dir="auto">
          {title()}
        </h3>
        <span class="mr-auto flex-none text-xs leading-4 whitespace-nowrap text-muted-foreground tabular-nums">
          {count.format(n())} {n() === 1 ? "message" : "messages"}
        </span>
        <Show when={props.onClose}>
          <button
            type="button"
            aria-label="Close comment"
            onClick={() => props.onClose?.()}
            class={cn(
              "grid size-7 flex-none place-items-center rounded-[6px] text-black/45 transition-colors hover:bg-black/[0.03] hover:text-foreground dark:text-white/50 dark:hover:bg-white/[0.04]",
              FOCUS,
            )}
          >
            <X class="size-4" strokeWidth={1.5} />
          </button>
        </Show>
      </header>

      <div
        ref={(el) => (morph = el)}
        class={cn("flex-none overflow-hidden", smooth() && `transition-[height] duration-[380ms] ${EASE}`)}
      >
        <div
          ref={(el) => (list = el)}
          aria-live="polite"
          class="grid max-h-[340px] [scrollbar-width:none] content-start gap-4 overflow-y-auto [mask-image:linear-gradient(transparent,#000_12px,#000_calc(100%_-_10px),transparent)] px-4 pt-4 pb-3 [&::-webkit-scrollbar]:hidden"
        >
          <For each={messages()}>
            {(m) => (
              <article class="min-w-0">
                <div class={cn("flex min-w-0 items-center gap-2", IN)}>
                  <Avatar name={m.author.name} src={m.author.avatar} size={20} />
                  <span class="min-w-0 truncate font-medium" title={m.author.name} dir="auto">
                    {m.author.name}
                  </span>
                  <time
                    dateTime={new Date(m.createdAt).toISOString()}
                    class="ml-auto flex-none text-xs leading-4 whitespace-nowrap text-black/30 tabular-nums dark:text-white/30"
                  >
                    {ago(+m.createdAt, now())}
                  </time>
                </div>
                <Show when={m.text}>
                  <p
                    dir="auto"
                    class={cn(
                      "mt-1 ml-7 text-start [overflow-wrap:anywhere] whitespace-pre-line",
                      IN,
                      "delay-[80ms]",
                    )}
                  >
                    {m.text}
                  </p>
                </Show>
              </article>
            )}
          </For>
        </div>
      </div>

      {/* The reply row lies right in the card – no own fill, no line above */}
      <form
        class="flex flex-none items-center gap-2 pt-1 pr-2.5 pb-2.5 pl-4"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <input
          value={draft()}
          onInput={(e) => setDraft(e.currentTarget.value)}
          placeholder={props.placeholder ?? "Add comment…"}
          aria-label="Reply"
          class="h-7 min-w-0 flex-1 bg-transparent caret-[#0060e2c3] outline-none placeholder:text-black/30 dark:caret-[#4fb0fe] dark:placeholder:text-white/30 pointer-coarse:h-[34px]"
        />
        <button
          type="submit"
          aria-label="Send reply"
          disabled={!draft().trim()}
          class={cn(
            "grid size-7 flex-none place-items-center rounded-[6px] bg-foreground/90 text-background transition-[background-color,color,transform] duration-200 enabled:active:scale-[0.94] disabled:bg-black/[0.06] disabled:text-black/30 dark:disabled:bg-white/[0.08] dark:disabled:text-white/30 pointer-coarse:size-[34px]",
            FOCUS,
          )}
        >
          <ArrowUp class="size-4" strokeWidth={2} />
        </button>
      </form>
    </section>
  );
}
