/*
 * ChangeSummary – ported from affectUI "Change Summary" (clean style).
 * Source: https://www.affectui.com/components/change-summary
 *         https://github.com/flohoeller/affectui/blob/main/components/change-summary-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, Show, children, type JSX } from "solid-js";
import { ArrowDown, ArrowUp, Minus } from "lucide-solid";
import { cn } from "~/lib/utils";
import { HAIRLINE, MUTED, SURFACE, TONE } from "../tones";

export type MetricChange = {
  label: string;
  /** What happened, in words, e.g. "Up 18% to 42" */
  change: string;
  /** good: green arrow · bad: red arrow · neutral: gray dash */
  tone?: "good" | "bad" | "neutral";
  /** Direction of the arrow – defaults to up for good, down for bad */
  direction?: "up" | "down";
};

export type ChangeSummaryProps = {
  title?: string;
  /** Small text on the right of the heading, e.g. "This week" */
  period?: string;
  icon?: JSX.Element;
  changes: MetricChange[];
  class?: string;
};

/** The trend mark: a small tinted square, no strokes */
const MARK = {
  good: cn(TONE.success.soft, TONE.success.fg),
  bad: cn(TONE.danger.soft, TONE.danger.fg),
  neutral: cn(TONE.neutral.soft, "text-black/45 dark:text-white/50"),
} as const;

const QUIET = "text-black/45 dark:text-white/46";

/** What moved since last time, one metric per row, in one white card */
export function ChangeSummary(props: ChangeSummaryProps) {
  const title = () => props.title ?? "What's changed";
  const icon = children(() => props.icon);
  return (
    <section
      aria-label={title()}
      class={cn(
        "@container w-full max-w-[480px] overflow-hidden text-[13px] leading-5 antialiased",
        SURFACE,
        props.class,
      )}
    >
      <header class="flex h-11 items-center justify-between gap-3 px-4 @max-[400px]:px-3.5">
        <span class="inline-flex min-w-0 items-center gap-2 font-medium whitespace-nowrap text-foreground">
          <span
            class={cn(
              "grid size-4 flex-none place-items-center overflow-hidden [&>:is(img,svg)]:size-4 [&>:is(img,svg)]:object-contain",
              QUIET,
            )}
          >
            {icon() ?? <ChangesIcon />}
          </span>
          <span class="min-w-0 truncate" dir="auto" title={title()}>
            {title()}
          </span>
        </span>
        <Show when={props.period}>
          {(period) => (
            <span
              class={cn("max-w-1/2 min-w-0 truncate text-xs leading-4", QUIET)}
              dir="auto"
              title={period()}
            >
              {period()}
            </span>
          )}
        </Show>
      </header>
      <Show when={props.changes.length > 0}>
        <dl class="m-0">
          <For each={props.changes}>{(change, i) => <ChangeRow change={change} index={i()} />}</For>
        </dl>
      </Show>
    </section>
  );
}

function ChangeRow(props: { change: MetricChange; index: number }) {
  // Anything but good or bad reads as neutral, so the mark always has its tint
  const tone = () =>
    props.change.tone === "good" || props.change.tone === "bad" ? props.change.tone : "neutral";
  const down = () => (props.change.direction ?? (tone() === "bad" ? "down" : "up")) === "down";
  return (
    <div
      class={cn(
        "grid min-h-12 grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] items-center gap-4 border-t-[0.5px] px-4 pointer-coarse:min-h-13",
        "transition-colors duration-150 hover:bg-black/[0.015] dark:hover:bg-white/[0.025]",
        "animate-in ease-[cubic-bezier(0.22,1,0.36,1)] animation-duration-520 fade-in-0 fill-mode-both slide-in-from-bottom-1 motion-reduce:animate-none",
        // Narrow: each metric stacks above its change, so the text wraps instead of being cut off
        "@max-[400px]:grid-cols-1 @max-[400px]:gap-1 @max-[400px]:px-3.5 @max-[400px]:py-2.5",
        HAIRLINE,
      )}
      // The stagger stops after twelve rows, so a long list is all there at once
      style={{ "--tw-animation-delay": `${120 + Math.min(props.index, 12) * 70}ms` }}
    >
      <dt
        class="truncate text-start font-medium @max-[400px]:whitespace-normal"
        dir="auto"
        title={props.change.label}
      >
        {props.change.label}
      </dt>
      <dd class={cn("m-0 flex min-w-0 items-center gap-2 @max-[400px]:items-start", MUTED)}>
        <span
          aria-hidden="true"
          class={cn("grid size-5 flex-none place-items-center rounded-[5px]", MARK[tone()])}
        >
          <Show when={tone() !== "neutral"} fallback={<Minus size={12} strokeWidth={1.5} />}>
            <Show when={down()} fallback={<ArrowUp size={12} strokeWidth={1.5} />}>
              <ArrowDown size={12} strokeWidth={1.5} />
            </Show>
          </Show>
        </span>
        {/* The change keeps its numbers: it wraps up to three lines instead of being cut off */}
        <span
          class="line-clamp-3 text-start wrap-anywhere whitespace-pre-line"
          dir="auto"
          title={props.change.change}
        >
          {props.change.change}
        </span>
      </dd>
    </div>
  );
}

/** Thin lines, round caps – the default heading icon */
const ChangesIcon = () => (
  <svg
    viewBox="0 0 16 16"
    width="16"
    height="16"
    fill="none"
    stroke="currentColor"
    stroke-width="1.1"
    stroke-linecap="round"
    aria-hidden="true"
  >
    <path d="M2.5 4h4M2.5 8h8M6.5 12h7M9.5 4h1" />
  </svg>
);
