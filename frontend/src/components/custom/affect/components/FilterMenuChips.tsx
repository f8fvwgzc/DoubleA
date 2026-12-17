/*
 * FilterMenuChips – the active-filter row of FilterMenu, ported from affectUI "Filter Menu" (clean style).
 * Source: https://www.affectui.com/components/filter-menu
 *         https://github.com/flohoeller/affectui/blob/main/components/filter-menu-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createSignal, For, Index, on, onCleanup, onMount, Show } from "solid-js";
import { X } from "lucide-solid";
import { cn } from "~/lib/utils";
import { FOCUS } from "../tones";
import type { FilterGroup, FilterOption } from "./FilterMenu";

export type FilterChip = { group: FilterGroup; option: FilterOption; label: string };

/** Gap between chips, in px – matches gap-1 */
const CHIP_GAP = 4;
const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
const CHIP =
  "inline-flex h-6 flex-none items-center gap-0.5 rounded-[6px] bg-black/[0.06] pr-[3px] pl-2 text-xs leading-4 font-medium whitespace-nowrap pointer-coarse:h-8 dark:bg-white/[0.08]";
const MORE = "px-2 text-black/60 tabular-nums cursor-default dark:text-white/60";
const ROLL = `inline-block animate-in fill-mode-both fade-in slide-in-from-bottom-[60%] duration-300 ${EASE} motion-reduce:animate-none`;

/** Active filters on one line: as many chips as fit, the rest hide behind "+N"; the row glides to its height */
export function FilterMenuChips(props: { chips: FilterChip[]; onRemove: (chip: FilterChip) => void }) {
  const [fit, setFit] = createSignal(Infinity);
  const [smooth, setSmooth] = createSignal(false);
  let outer!: HTMLDivElement;
  let row!: HTMLDivElement;
  let measure!: HTMLDivElement;

  // A hidden copy of the chips (plus a "+99" sample) is measured to know their widths before they are placed
  const place = () => {
    const widths = [...measure.children].map((el) => (el as HTMLElement).offsetWidth + CHIP_GAP);
    const more = widths.pop() ?? 0;
    const style = getComputedStyle(row);
    const room = row.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) + CHIP_GAP;
    let used = 0;
    let n = 0;
    for (; n < widths.length; n++) {
      const rest = n + 1 < widths.length ? more : 0;
      if (used + widths[n] + rest > room) break;
      used += widths[n];
    }
    setFit(n);
  };

  onMount(() => {
    const sync = () => (outer.style.height = `${row.offsetHeight}px`);
    sync();
    const ro = new ResizeObserver(() => {
      place();
      sync();
    });
    ro.observe(row);
    const frame = requestAnimationFrame(() => setSmooth(true));
    onCleanup(() => {
      ro.disconnect();
      cancelAnimationFrame(frame);
    });
  });
  createEffect(on(() => props.chips.map((c) => c.label).join("\u0000"), place));

  const shown = () => props.chips.slice(0, fit());
  const hidden = () => props.chips.slice(fit());
  const hiddenLabels = () =>
    hidden()
      .map((c) => c.label)
      .join(", ");

  return (
    <div
      ref={(el) => (outer = el)}
      class={cn("overflow-hidden", smooth() && `transition-[height] duration-[320ms] ${EASE}`)}
    >
      <div
        ref={(el) => (row = el)}
        aria-live="polite"
        class={cn("relative flex flex-nowrap gap-1 overflow-hidden px-4 pb-3", !props.chips.length && "pb-0")}
      >
        <div
          ref={(el) => (measure = el)}
          aria-hidden="true"
          class="pointer-events-none invisible absolute top-0 left-0 flex w-max gap-1"
        >
          <For each={props.chips}>
            {(c) => (
              <span class={CHIP}>
                <span class="max-w-[180px] min-w-0 truncate">{c.label}</span>
                <span class="size-[18px] pointer-coarse:size-[26px]" />
              </span>
            )}
          </For>
          <span class={cn(CHIP, MORE)}>+99</span>
        </div>
        {/* By position, like the source: a chip that moves up keeps its node and doesn't pop in again */}
        <Index each={shown()}>
          {(c) => (
            <span
              class={cn(
                CHIP,
                `animate-in duration-[260ms] zoom-in-90 fade-in ${EASE} motion-reduce:animate-none`,
              )}
            >
              <span class="max-w-[180px] min-w-0 truncate" dir="auto" title={c().label}>
                {c().label}
              </span>
              <button
                type="button"
                aria-label={`Remove ${c().label}`}
                onClick={() => props.onRemove(c())}
                class={cn(
                  "grid size-[18px] flex-none place-items-center rounded-[4px] text-black/45 transition-colors duration-150 hover:bg-black/[0.06] hover:text-foreground dark:text-white/50 dark:hover:bg-white/[0.08] pointer-coarse:size-[26px]",
                  FOCUS,
                )}
              >
                <X class="size-3" strokeWidth={1.75} />
              </button>
            </span>
          )}
        </Index>
        <Show when={hidden().length}>
          <span
            class={cn(CHIP, MORE)}
            title={hiddenLabels()}
            aria-label={`${hidden().length} more: ${hiddenLabels()}`}
          >
            <Show when={hidden().length} keyed>
              {(n) => <span class={ROLL}>+{n}</span>}
            </Show>
          </span>
        </Show>
      </div>
    </div>
  );
}
