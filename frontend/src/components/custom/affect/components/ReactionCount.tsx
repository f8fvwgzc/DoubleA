/*
 * ReactionCount – the rolling count of ReactionBar, ported from affectUI "Reaction Bar" (clean style).
 * Source: https://www.affectui.com/components/reaction-bar
 *         https://github.com/flohoeller/affectui/blob/main/components/reaction-bar-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createSignal, For, onMount } from "solid-js";
import { cn } from "~/lib/utils";

/** 1234 → "1.2K" – rounded so 999,950 reads "1M", not "1000K" */
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
export const shortCount = (n: number) =>
  n >= 10_000 && n < 1_000_000 ? compact.format(Math.round(n / 1000) * 1000) : compact.format(n);

/** The count glides to its new width; each changed digit rolls in from below */
export function ReactionCount(props: { value: number }) {
  const text = () => (props.value > 0 ? shortCount(props.value) : "");
  // Position from the right plus the digit: only digits that changed get a new node, and so roll in
  const digits = () =>
    text()
      .split("")
      .map((d, i, all) => `${all.length - i}:${d}`);
  const [smooth, setSmooth] = createSignal(false);
  let outer!: HTMLSpanElement;
  let inner!: HTMLSpanElement;
  createEffect(() => {
    text();
    outer.style.width = `${inner.offsetWidth}px`;
  });
  onMount(() => requestAnimationFrame(() => setSmooth(true)));
  return (
    <span
      ref={(el) => (outer = el)}
      aria-hidden="true"
      class={cn(
        "inline-block h-5 w-0 overflow-hidden",
        smooth() &&
          "transition-[width] duration-[400ms] ease-[cubic-bezier(0.85,0,0.15,1)] motion-reduce:transition-none",
      )}
    >
      <span
        ref={(el) => (inner = el)}
        class={cn("inline-flex whitespace-nowrap tabular-nums", text() && "pr-0.5 pl-1.5")}
      >
        <For each={digits()}>
          {(d) => (
            <span class="inline-block animate-in duration-[400ms] ease-[cubic-bezier(0.85,0,0.15,1)] fill-mode-both fade-in slide-in-from-bottom-[70%] motion-reduce:animate-none">
              {d.slice(d.indexOf(":") + 1)}
            </span>
          )}
        </For>
      </span>
    </span>
  );
}
