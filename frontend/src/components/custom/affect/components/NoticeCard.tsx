/*
 * NoticeCard – one card of NotificationStack, ported from affectUI "Notification Stack" (clean style).
 * Source: https://www.affectui.com/components/notification-stack
 *         https://github.com/flohoeller/affectui/blob/main/components/notification-stack-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Match, onCleanup, Show, Switch } from "solid-js";
import { ArrowRight, X } from "lucide-solid";
import { cn } from "~/lib/utils";
import { FOCUS, SURFACE } from "../tones";
import { Avatar } from "./Avatar";
import type { Notice, NoticePattern } from "./NotificationStack";

/** How far each card behind peeks out below the one in front, in px */
export const PEEK = 12;

export type NoticeCardProps = {
  notice: Notice;
  /** 0 is the front card, 1 and 2 peek out below it, -1 is on its way out */
  depth: number;
  /** The front card's full height */
  front: number;
  /** This card's own full height, once measured */
  height?: number;
  onMeasure: (height: number) => void;
  onDismiss: () => void;
};

const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
const ACTION = cn(
  "mt-3 inline-flex min-h-7 max-w-full items-center gap-1.5 rounded-[6px] bg-card px-2.5 py-1 text-start text-[13px] font-medium [overflow-wrap:anywhere] text-foreground no-underline transition-[box-shadow,transform] duration-150 active:scale-[0.97] dark:bg-white/[0.04] pointer-coarse:min-h-9 pointer-coarse:px-3.5",
  "shadow-[0_0_0_0.5px_rgba(0,0,0,0.06),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] hover:shadow-[0_0_0_0.5px_rgba(0,0,0,0.1),0_1px_1px_-1px_rgba(0,0,0,0.12),0_1px_3px_0_rgba(0,0,0,0.07)]",
  "dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.1),0_1px_2px_0_rgba(0,0,0,0.4)] dark:hover:shadow-[0_0_0_0.5px_rgba(255,255,255,0.16),0_1px_2px_0_rgba(0,0,0,0.4)]",
  FOCUS,
);

export function NoticeCard(props: NoticeCardProps) {
  const n = props.notice;
  const gone = () => props.depth === -1;
  const depth = () => Math.max(0, props.depth);
  const isBehind = () => !gone() && depth() > 0;
  // Cards behind line up on the front card's bottom edge, a little lower and smaller each; a card behind that is
  // taller than the front one is cut to its height, so it never peeks out above
  const transform = () => {
    if (gone()) return "translateX(40px) scale(0.98)";
    const d = Math.min(depth(), 2);
    const y = d === 0 ? 0 : props.front - Math.min(props.height ?? props.front, props.front) + d * PEEK;
    return `translateY(${y}px) scale(${1 - d * 0.05})`;
  };
  // The body's full height, also for a card behind that is cut to the front card's height (the line art is left out)
  const observe = (el: HTMLElement) => {
    const ro = new ResizeObserver(() => props.onMeasure(el.offsetHeight));
    ro.observe(el);
    onCleanup(() => ro.disconnect());
  };

  return (
    // Only the cards that can show are rendered – a long list stays light
    <Show when={gone() || depth() <= 3}>
      <article
        aria-labelledby={`${n.id}-title`}
        aria-hidden={isBehind() || undefined}
        inert={isBehind() || gone()}
        style={{
          "z-index": gone() ? 10 : 10 - depth(),
          transform: transform(),
          opacity: gone() || depth() > 2 ? 0 : undefined,
          "max-height": isBehind() && props.front ? `${props.front}px` : undefined,
        }}
        class={cn(
          "absolute inset-x-0 top-0 origin-bottom overflow-hidden motion-reduce:transition-none",
          SURFACE,
          EASE,
          gone()
            ? "transition-[transform,opacity] duration-[320ms,240ms]"
            : "transition-[transform,opacity,box-shadow] duration-[460ms,300ms,300ms]",
          // Cards behind show only their edge
          "[&>*]:transition-opacity [&>*]:duration-[260ms] motion-reduce:[&>*]:transition-none",
          (gone() || depth() > 0) && "[&>*]:opacity-0",
        )}
      >
        <Pattern kind={n.pattern ?? "orbit"} />
        <div ref={observe} class="relative pt-3 pr-3 pb-4 pl-4">
          <div class="mb-2 flex min-h-7 items-center justify-between gap-2">
            <div class="flex min-w-0 items-center gap-2">
              <Show when={n.actor}>{(a) => <Avatar name={a().name} src={a().src} size={20} />}</Show>
              <Show when={n.badge}>
                <span
                  dir="auto"
                  title={n.badge}
                  class="min-w-0 truncate rounded-[5px] bg-black/[0.06] px-1.5 py-0.5 text-[10px] leading-4 font-medium tracking-[0.5px] text-black/60 uppercase dark:bg-white/[0.08] dark:text-white/60"
                >
                  {n.badge}
                </span>
              </Show>
            </div>
            <button
              type="button"
              aria-label={`Dismiss ${n.title}`}
              onClick={(e) => {
                e.stopPropagation();
                props.onDismiss();
              }}
              class={cn(
                "grid size-7 flex-none place-items-center rounded-[6px] text-black/45 transition-colors duration-150 hover:bg-black/[0.03] hover:text-foreground dark:text-white/45 dark:hover:bg-white/[0.04] pointer-coarse:size-9",
                FOCUS,
              )}
            >
              <X class="size-4" strokeWidth={1.5} />
            </button>
          </div>
          <h3
            id={`${n.id}-title`}
            dir="auto"
            class="pr-1 text-[15px] leading-6 font-medium [overflow-wrap:anywhere]"
          >
            {n.title}
          </h3>
          <p dir="auto" class="mt-0.5 max-w-[38ch] pr-1 whitespace-pre-line text-black/60 dark:text-white/60">
            {n.text}
          </p>
          <Show when={n.action}>
            {(a) => (
              <Show
                when={a().href}
                fallback={
                  <button type="button" dir="auto" class={ACTION} onClick={() => a().onClick?.()}>
                    {a().label}
                  </button>
                }
              >
                <a
                  dir="auto"
                  href={a().href}
                  class={ACTION}
                  onClick={() => a().onClick?.()}
                  target={a().external ? "_blank" : undefined}
                  rel={a().external ? "noreferrer" : undefined}
                >
                  {a().label}
                  <Show when={a().external}>
                    <ArrowRight
                      class="size-4 -rotate-45 text-black/45 dark:text-white/45"
                      strokeWidth={1.5}
                    />
                  </Show>
                </a>
              </Show>
            )}
          </Show>
        </div>
      </article>
    </Show>
  );
}

const DOT = "fill-[#0060e2c3] stroke-none dark:fill-[#4fb0fe]";

/** Quiet hairline art for the top-right corner, with one blue mark – fades out towards the text */
function Pattern(props: { kind: NoticePattern }) {
  return (
    <svg
      viewBox="0 0 220 160"
      fill="none"
      aria-hidden="true"
      class="pointer-events-none absolute top-0 right-0 h-40 w-[220px] [mask-image:radial-gradient(120%_110%_at_100%_0%,#000_20%,transparent_70%)] stroke-black/[0.07] [stroke-width:0.75] dark:stroke-white/[0.07]"
    >
      <Switch>
        <Match when={props.kind === "grid"}>
          {[30, 60, 90, 120, 150, 180, 210].map((x) => (
            <path d={`M${x} 0v160`} />
          ))}
          {[20, 50, 80, 110, 140].map((y) => (
            <path d={`M0 ${y}h220`} />
          ))}
          <rect x="150" y="50" width="30" height="30" class="fill-[#0060e20d] dark:fill-[#4d8dff1a]" />
          <circle cx="180" cy="50" r="3.5" class={DOT} />
        </Match>
        <Match when={props.kind === "rays"}>
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <path
              d={`M210 6 L${210 - Math.cos((i * Math.PI) / 16) * 230} ${6 + Math.sin((i * Math.PI) / 16) * 230}`}
            />
          ))}
          <path d="M120 6a90 90 0 0 0 90 90" />
          <circle cx="146" cy="70" r="3.5" class={DOT} />
        </Match>
        <Match when={props.kind === "orbit"}>
          <circle cx="190" cy="10" r="46" />
          <circle cx="190" cy="10" r="86" />
          <circle cx="190" cy="10" r="128" />
          <path d="M60 160 220 0M0 58h220M150 0v160" />
          <circle cx="150" cy="58" r="3.5" class={DOT} />
        </Match>
      </Switch>
    </svg>
  );
}
