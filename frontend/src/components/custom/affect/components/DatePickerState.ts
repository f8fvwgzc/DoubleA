/*
 * DatePickerState – ported from affectUI "Date Picker" (clean style).
 * Source: https://www.affectui.com/components/date-picker
 *         https://github.com/flohoeller/affectui/blob/main/components/date-picker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { batch, createEffect, createMemo, createSignal, on, untrack, type JSX } from "solid-js";
import { addMonths, clamp, day, localeWeekStart, makeFormats, safeLocale } from "./DatePickerDays";
import { same, startOfMonth, valid } from "./DatePickerDays";

export type DatePickerProps = {
  /** The chosen day – makes it controlled; null shows the placeholder */
  value?: Date | null;
  /** Starting day when uncontrolled */
  defaultValue?: Date | null;
  /** Called with the picked day (local midnight) */
  onChange?: (date: Date) => void;
  /** Days before / after these can't be picked */
  min?: Date;
  max?: Date;
  /** Rules out single days, e.g. weekends – they stay visible but can't be picked */
  isDateDisabled?: (date: Date) => boolean;
  /** BCP 47 locale for month names, weekdays and the shown value – defaults to the browser's */
  locale?: string;
  /** 0 = Sunday … 6 = Saturday – defaults to the locale's first day of the week */
  weekStartsOn?: 0 | 1 | 2 | 3 | 4 | 5 | 6;
  placeholder?: string;
  /** Shown above the field and tied to it */
  label?: JSX.Element;
  /** A quiet line under the field – the error takes its place while there is one */
  hint?: JSX.Element;
  /** Marks the field invalid and shows this under it, in place of the hint */
  error?: JSX.Element;
  /** "Optional" next to the label */
  optional?: boolean;
  /** sm 28 · md 32 · lg 36 high */
  size?: "sm" | "md" | "lg";
  disabled?: boolean;
  /** Sends the day as YYYY-MM-DD with a form, through a hidden input */
  name?: string;
  required?: boolean;
  /** "Today" for the marker – defaults to the real today */
  today?: Date;
  /** Open the calendar right away (it doesn't take the focus) – nice for previews */
  defaultOpen?: boolean;
  id?: string;
  class?: string;
  "aria-label"?: string;
};

/** The picker's state: the value, the shown month, the roving day and where the focus goes */
export function createDatePickerState(props: DatePickerProps) {
  const loc = createMemo(() => safeLocale(props.locale));
  const fmt = createMemo(() => makeFormats(loc()));
  const weekStart = createMemo(() => {
    const w = props.weekStartsOn;
    return w != null && w >= 0 && w <= 6 ? Math.floor(w) : localeWeekStart(loc());
  });
  const today = createMemo(() => day(valid(props.today) ? props.today : new Date()), undefined, {
    equals: same,
  });
  const minDay = createMemo(() => (valid(props.min) ? day(props.min) : undefined));
  const maxDay = createMemo(() => {
    const m = valid(props.max) ? day(props.max) : undefined;
    const lo = minDay();
    return m && (!lo || m >= lo) ? m : undefined;
  });
  const blocked = (d: Date) => {
    const lo = minDay();
    const hi = maxDay();
    return (!!lo && d < lo) || (!!hi && d > hi) || !!props.isDateDisabled?.(d);
  };

  const [own, setOwn] = createSignal(valid(props.defaultValue) ? day(props.defaultValue) : null);
  const value = createMemo(
    () => (props.value !== undefined ? (valid(props.value) ? day(props.value) : null) : own()),
    undefined,
    { equals: (a, b) => a === b || same(a, b) },
  );
  const startDay = () => clamp(value() ?? today(), minDay(), maxDay());
  const [open, setOpen] = createSignal(!!props.defaultOpen && !props.disabled);
  const [focus, setFocus] = createSignal(startDay());
  const [month, setMonth] = createSignal(startOfMonth(focus()));
  const [dir, setDir] = createSignal<1 | -1>(1);
  let panel: HTMLElement | undefined;
  // Only an opening or the keys move the focus onto a day – not a press on the month arrows, not a preview
  let moveFocus = false;

  // Untracked: Kobalte calls this inside its focus-scope effect, which must not re-run when the day moves
  const focusDay = () => {
    if (!moveFocus) return;
    const el = panel?.querySelector<HTMLButtonElement>(`[data-day="${untrack(focus).getTime()}"]`);
    el?.focus({ preventScroll: true });
  };
  // The focus follows the roving day after an opening or a key
  createEffect(on([focus, month], () => open() && focusDay(), { defer: true }));

  const show = () => {
    if (props.disabled) return;
    const d = startDay();
    moveFocus = true;
    batch(() => {
      setFocus(d);
      setMonth(startOfMonth(d));
      setOpen(true);
    });
  };
  const hide = () => {
    moveFocus = false;
    setOpen(false);
  };
  const pick = (d: Date) => {
    if (blocked(d)) return;
    if (props.value === undefined) setOwn(d);
    if (!same(d, value())) props.onChange?.(d);
    hide();
  };
  const goMonth = (next: Date) => {
    const m = startOfMonth(next);
    if (m.getTime() === month().getTime()) return;
    setDir(m > month() ? 1 : -1);
    setMonth(m);
  };

  return {
    fmt,
    weekStart,
    today,
    value,
    open,
    focus,
    month,
    dir,
    blocked,
    show,
    hide,
    pick,
    focusDay,
    setPanel: (el: HTMLElement) => (panel = el),
    /** A press in the grid – the focus follows the pointer, not the roving day */
    press: () => (moveFocus = false),
    canPrev: () => !minDay() || startOfMonth(minDay()!) < month(),
    canNext: () => !maxDay() || startOfMonth(maxDay()!) > month(),
    /** The month arrows: the focus stays on the arrow, the roving day follows into the new month */
    shift: (n: number) => {
      moveFocus = false;
      batch(() => {
        setFocus(clamp(addMonths(focus(), n), minDay(), maxDay()));
        goMonth(new Date(month().getFullYear(), month().getMonth() + n, 1));
      });
    },
    /** A key moved the roving day */
    move: (d: Date) => {
      const next = clamp(d, minDay(), maxDay());
      moveFocus = true;
      batch(() => {
        setFocus(next);
        goMonth(next);
      });
    },
    setFocus,
  };
}
