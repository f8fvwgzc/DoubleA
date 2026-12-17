/*
 * Badge – ported from affectUI "Badge" (clean style).
 * Source: https://www.affectui.com/components/badge
 *         https://github.com/flohoeller/affectui/blob/main/components/badge-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";
import { TONE, toneOf, type Tone } from "../tones";

export type BadgeProps = Omit<JSX.HTMLAttributes<HTMLSpanElement>, "children"> & {
  /** neutral: gray · info: blue, running · success: green, done · warning: orange, needs you · danger: red · purple: a kind */
  tone?: Tone;
  /** sm: 18px high, 11px text · md: 20px high, 12px text */
  size?: "sm" | "md";
  /** A small dot in the tone's color before the text */
  dot?: boolean;
  /** The dot pulses softly – for running and live states */
  live?: boolean;
  /** An icon before the text (e.g. a lucide-solid icon) */
  icon?: JSX.Element;
  /** Makes it a round count: the number in place of the text, "99+" above max */
  count?: number;
  max?: number;
  children?: JSX.Element;
};

const fmt = (v: number) => new Intl.NumberFormat().format(v);

/** 7 · 1,234 · 99+ – whole numbers, never below zero */
export const formatCount = (count: number, max = 99) => {
  const n = Math.max(0, Math.floor(count));
  const top = Math.max(0, Math.floor(Number.isFinite(max) ? max : 99));
  return n > top ? `${fmt(top)}+` : fmt(n);
};

/** A small status label – the one place a status gets its color. Renders nothing when it has nothing to say. */
export function Badge(props: BadgeProps) {
  const [l, rest] = splitProps(props, [
    "tone",
    "size",
    "dot",
    "live",
    "icon",
    "count",
    "max",
    "class",
    "children",
  ]);
  const tone = () => TONE[toneOf(l.tone)];
  const md = () => l.size === "md";
  const isCount = () => typeof l.count === "number" && Number.isFinite(l.count);
  const lead = () => (isCount() ? null : l.live || l.dot ? "dot" : l.icon ? "icon" : null);
  const empty = () =>
    !isCount() && !lead() && (l.children == null || l.children === false || l.children === "");

  return (
    <Show when={!empty()}>
      <span
        class={cn(
          "inline-flex max-w-full shrink-0 items-center align-middle font-medium whitespace-nowrap tabular-nums antialiased",
          md()
            ? "h-5 gap-[5px] rounded-[5px] px-[7px] text-xs"
            : "h-[18px] gap-1 rounded-[4px] px-1.5 text-[11px]",
          lead() && (md() ? "ps-[5px]" : "ps-1"),
          isCount() && "min-w-[18px] justify-center rounded-full px-[5px]",
          tone().soft,
          tone().fg,
          l.class,
        )}
        {...rest}
      >
        <Show when={lead() === "dot"}>
          <span aria-hidden="true" class={cn("relative mx-px size-1.5 shrink-0 rounded-full", tone().dot)}>
            <Show when={l.live}>
              <span
                class={cn(
                  "absolute inset-0 animate-ping rounded-full opacity-50 motion-reduce:hidden",
                  tone().dot,
                )}
              />
            </Show>
          </span>
        </Show>
        <Show when={lead() === "icon"}>
          <span
            aria-hidden="true"
            class={cn("grid shrink-0 place-items-center [&_svg]:size-full", md() ? "size-[13px]" : "size-3")}
          >
            {l.icon}
          </span>
        </Show>
        <Show when={isCount()} fallback={<span class="min-w-0 truncate">{l.children}</span>}>
          {formatCount(l.count!, l.max)}
        </Show>
      </span>
    </Show>
  );
}
