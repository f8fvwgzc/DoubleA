/*
 * DatePickerDays – ported from affectUI "Date Picker" (clean style).
 * Source: https://www.affectui.com/components/date-picker
 *         https://github.com/flohoeller/affectui/blob/main/components/date-picker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
// Local days with Date and Intl only – no date library.

export const valid = (d?: Date | null): d is Date => d instanceof Date && !Number.isNaN(d.getTime());
export const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
export const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
export const startOfMonth = (d: Date) => new Date(d.getFullYear(), d.getMonth(), 1);
const daysIn = (y: number, m: number) => new Date(y, m + 1, 0).getDate();
/** The same day n months on – Jan 31 + 1 month is Feb 28, not Mar 3 */
export const addMonths = (d: Date, n: number) =>
  new Date(
    d.getFullYear(),
    d.getMonth() + n,
    Math.min(d.getDate(), daysIn(d.getFullYear(), d.getMonth() + n)),
  );
export const same = (a?: Date | null, b?: Date | null) => !!a && !!b && a.getTime() === b.getTime();
export const sameMonth = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
export const clamp = (d: Date, min?: Date, max?: Date) => (min && d < min ? min : max && d > max ? max : d);
const pad = (n: number) => String(n).padStart(2, "0");
/** YYYY-MM-DD in local time, what a form sends */
export const iso = (d: Date) =>
  `${String(d.getFullYear()).padStart(4, "0")}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** Six weeks from the start of the week the month begins in – always 42 days, so the card never changes height */
export function weeks(month: Date, weekStart: number) {
  const first = startOfMonth(month);
  const start = addDays(first, -((first.getDay() - weekStart + 7) % 7));
  return Array.from({ length: 6 }, (_row, w) =>
    Array.from({ length: 7 }, (_cell, i) => addDays(start, w * 7 + i)),
  );
}

/** A locale the browser knows, or undefined (the browser's own) */
export function safeLocale(locale?: string) {
  if (!locale) return undefined;
  try {
    return Intl.getCanonicalLocales(locale)[0];
  } catch {
    return undefined;
  }
}

/** Regions whose week starts on Sunday – only used where the browser can't tell (no Intl week info) */
const SUNDAY_FIRST = new Set("US CA MX BR JP KR TW HK IL PH IN ZA SA PE CO VE GT PR".split(" "));

/** 0 = Sunday … 6 = Saturday, from the locale's own week */
export function localeWeekStart(locale?: string): number {
  try {
    type WeekInfo = { firstDay: number };
    type WeekLocale = Intl.Locale & { getWeekInfo?: () => WeekInfo; weekInfo?: WeekInfo };
    const loc = new Intl.Locale(locale ?? new Intl.DateTimeFormat().resolvedOptions().locale) as WeekLocale;
    const info = loc.getWeekInfo?.() ?? loc.weekInfo;
    if (info && info.firstDay >= 1 && info.firstDay <= 7) return info.firstDay % 7;
    const region = loc.maximize().region;
    return region && SUNDAY_FIRST.has(region) ? 0 : 1;
  } catch {
    return 1;
  }
}

/** The formats the picker needs – always the Gregorian calendar the grid is built on */
export function makeFormats(locale?: string) {
  const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale, { ...o, calendar: "gregory" });
  const dayNum = f({ day: "numeric" });
  return {
    value: f({ weekday: "short", month: "short", day: "numeric", year: "numeric" }),
    month: f({ month: "long", year: "numeric" }),
    long: f({ weekday: "long", month: "long", day: "numeric", year: "numeric" }),
    /** Only the number – "9", not "9日" – in the locale's digits */
    day: (d: Date) => dayNum.formatToParts(d).find((p) => p.type === "day")?.value ?? String(d.getDate()),
    wdShort: f({ weekday: "short" }),
    wdNarrow: f({ weekday: "narrow" }),
    wdLong: f({ weekday: "long" }),
  };
}
export type DayFormats = ReturnType<typeof makeFormats>;

/** Weekday heads: Latin scripts two letters (Mo, Tu); others their short name, or the narrow one when that is long */
export function weekdayHeads(row: Date[], fmt: DayFormats) {
  return row.map((d) => {
    const short = fmt.wdShort.format(d).replace(/\.$/, "");
    const text = /^\p{Script=Latin}/u.test(short)
      ? short.slice(0, 2)
      : short.length > 3
        ? fmt.wdNarrow.format(d)
        : short;
    return { key: d.getDay(), text, long: fmt.wdLong.format(d) };
  });
}

/** Where a key moves the roving day: arrows a day or a week, PageUp / PageDown a month (with Shift a year), Home / End the week's ends */
export function keyStep(e: KeyboardEvent, f: Date, weekStart: number, rtl: boolean): Date | undefined {
  const side = rtl ? -1 : 1;
  const offset = (f.getDay() - weekStart + 7) % 7;
  const moves: Record<string, () => Date> = {
    ArrowLeft: () => addDays(f, -side),
    ArrowRight: () => addDays(f, side),
    ArrowUp: () => addDays(f, -7),
    ArrowDown: () => addDays(f, 7),
    PageUp: () => addMonths(f, e.shiftKey ? -12 : -1),
    PageDown: () => addMonths(f, e.shiftKey ? 12 : 1),
    Home: () => addDays(f, -offset),
    End: () => addDays(f, 6 - offset),
  };
  return moves[e.key]?.();
}
