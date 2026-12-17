/*
 * DatePickerCalendar – ported from affectUI "Date Picker" (clean style).
 * Source: https://www.affectui.com/components/date-picker
 *         https://github.com/flohoeller/affectui/blob/main/components/date-picker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, Show, createMemo, type JSX } from "solid-js";
import { ChevronLeft, ChevronRight } from "lucide-solid";
import { cn } from "~/lib/utils";
import { FOCUS } from "../tones";
import { keyStep, same, sameMonth, weekdayHeads, weeks, type DayFormats } from "./DatePickerDays";

export type DatePickerCalendarProps = {
  month: Date;
  /** 1: the new month slides in from the end · -1: from the start */
  dir: 1 | -1;
  /** The roving day – the keys move it, Tab lands on it */
  focus: Date;
  value: Date | null;
  today: Date;
  /** 0 = Sunday … 6 = Saturday */
  weekStart: number;
  fmt: DayFormats;
  titleId: string;
  blocked: (d: Date) => boolean;
  canPrev: boolean;
  canNext: boolean;
  /** The month arrows: -1 or 1 */
  onShift: (n: number) => void;
  /** A key moved the roving day (the picker clamps it to min / max) */
  onMove: (d: Date) => void;
  onFocusDay: (d: Date) => void;
  onPick: (d: Date) => void;
  /** A press in the grid – the focus follows the pointer, not the roving day */
  onPress: () => void;
};

const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
const ROW =
  "grid grid-cols-[repeat(7,minmax(0,2rem))] justify-center pointer-coarse:grid-cols-[repeat(7,minmax(0,2.5rem))]";
const QUIET = "text-black/45 dark:text-white/46";
const ARROW = cn(
  "grid size-7 flex-none cursor-pointer place-items-center rounded-md transition-colors duration-100 hover:enabled:bg-black/[0.045] hover:enabled:text-foreground disabled:cursor-default disabled:opacity-35 dark:hover:enabled:bg-white/[0.07] rtl:[&>svg]:-scale-x-100",
  QUIET,
  FOCUS,
);
const HEAD = cn(
  "h-6 overflow-hidden p-0 text-center text-[10px] leading-6 font-medium tracking-[0.5px] whitespace-nowrap uppercase",
  QUIET,
);
const DAY =
  "relative m-0.5 cursor-pointer rounded-md text-[13px] leading-5 tabular-nums outline-none transition-[background-color,color,transform] duration-100 focus-visible:ring-2 focus-visible:ring-[#0060e2b3] focus-visible:ring-inset";

/** The month in the date picker: weekday heads and six weeks of days that touch */
export function DatePickerCalendar(props: DatePickerCalendarProps) {
  const rows = createMemo(() => weeks(props.month, props.weekStart));
  const heads = createMemo(() => weekdayHeads(rows()[0], props.fmt));
  // The day that Tab lands on: the focused one, or the first in the month when it scrolled out of view
  const tabDay = createMemo(() => {
    const all = rows().flat();
    if (all.some((d) => same(d, props.focus))) return props.focus;
    const inMonth = all.filter((d) => sameMonth(d, props.month));
    return inMonth.find((d) => !props.blocked(d)) ?? inMonth[0];
  });

  const onKey: JSX.EventHandler<HTMLElement, KeyboardEvent> = (e) => {
    const rtl = getComputedStyle(e.currentTarget).direction === "rtl";
    const next = keyStep(e, props.focus, props.weekStart, rtl);
    if (next || e.key === "Enter" || e.key === " ") e.preventDefault();
    if (next) props.onMove(next);
    else if (e.key === "Enter" || e.key === " ") props.onPick(props.focus);
  };

  const dayClass = (d: Date) => {
    const off = props.blocked(d);
    const chosen = same(d, props.value);
    const today = same(d, props.today);
    return cn(
      DAY,
      !off && "active:scale-[0.94]",
      !off && !chosen && "hover:bg-black/[0.045] dark:hover:bg-white/[0.07]",
      !sameMonth(d, props.month) && QUIET,
      off && "cursor-default text-black/[0.27] dark:text-white/[0.28]",
      // Today: blue, with a small dot under the number
      today &&
        "font-medium text-[#0060e2c3] after:absolute after:bottom-[3px] after:left-1/2 after:-ml-0.5 after:size-1 after:rounded-full after:bg-current dark:text-[#4fb0fe]",
      // The chosen day: a dark chip that pops in
      chosen &&
        "animate-in bg-black/[0.88] font-medium text-[#fcfcfc] ease-[cubic-bezier(0.34,1.56,0.64,1)] animation-duration-380 zoom-in-80 motion-reduce:animate-none dark:bg-white/90 dark:text-[#111113]",
      chosen && today && "after:bg-[#4fb0fe] dark:after:bg-[#0070d6]",
    );
  };

  return (
    <>
      <div class="mb-1 flex h-7 items-center gap-1">
        <button
          type="button"
          class={ARROW}
          aria-label="Previous month"
          disabled={!props.canPrev}
          onClick={() => props.onShift(-1)}
        >
          <ChevronLeft size={16} strokeWidth={1.5} />
        </button>
        <div
          id={props.titleId}
          aria-live="polite"
          class="min-w-0 flex-1 overflow-hidden text-center font-medium whitespace-nowrap text-foreground"
        >
          <Show when={props.month} keyed>
            {(m) => (
              <span class="block animate-in truncate animation-duration-220 fade-in-0 motion-reduce:animate-none">
                {props.fmt.month.format(m)}
              </span>
            )}
          </Show>
        </div>
        <button
          type="button"
          class={ARROW}
          aria-label="Next month"
          disabled={!props.canNext}
          onClick={() => props.onShift(1)}
        >
          <ChevronRight size={16} strokeWidth={1.5} />
        </button>
      </div>

      {/* The WAI-ARIA date picker pattern: a table as the grid */}
      <table
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-to-interactive-role -- table → grid is the APG pattern
        role="grid"
        tabIndex={-1}
        aria-labelledby={props.titleId}
        class="grid border-collapse outline-none"
        onKeyDown={onKey}
        onPointerDown={() => props.onPress()}
      >
        <thead class="grid">
          <tr class={ROW}>
            <For each={heads()}>
              {(h) => (
                <th scope="col" aria-label={h.long} class={HEAD}>
                  <abbr title={h.long} class="cursor-default no-underline">
                    {h.text}
                  </abbr>
                </th>
              )}
            </For>
          </tr>
        </thead>
        {/* A new month slides in from the side it came from */}
        <Show when={props.month} keyed>
          <tbody
            class={cn(
              "grid animate-in animation-duration-260 fade-in-0 motion-reduce:animate-none",
              EASE,
              props.dir > 0 ? "slide-in-from-right-3" : "slide-in-from-left-3",
            )}
          >
            <For each={rows()}>
              {(week) => (
                <tr class={ROW}>
                  <For each={week}>
                    {(d) => (
                      <td aria-selected={same(d, props.value)} class="grid h-8 p-0 pointer-coarse:h-10">
                        <button
                          type="button"
                          class={dayClass(d)}
                          data-day={d.getTime()}
                          tabIndex={same(d, tabDay()) ? 0 : -1}
                          aria-label={props.fmt.long.format(d)}
                          aria-current={same(d, props.today) ? "date" : undefined}
                          aria-disabled={props.blocked(d) || undefined}
                          onClick={() => props.onPick(d)}
                          onFocus={() => same(d, props.focus) || props.onFocusDay(d)}
                        >
                          {props.fmt.day(d)}
                        </button>
                      </td>
                    )}
                  </For>
                </tr>
              )}
            </For>
          </tbody>
        </Show>
      </table>
    </>
  );
}
