import { fmtDate } from "~/i18n/format";

/**
 * Calendar-day math on "YYYY-MM-DD" strings (R85). Due and target dates are calendar days, so they are read
 * as UTC dates and never shifted by a time zone. Instants (created_at, completed_at, now) become the local day
 * first, with `localYmd`. Strings in this shape sort and compare correctly as plain strings.
 */
export type Ymd = string;

const pad = (n: number) => String(n).padStart(2, "0");
const DAY_MS = 86_400_000;

/** The UTC calendar day of a Date. */
export const ymdOfUtc = (d: Date): Ymd =>
  `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;

/** The local calendar day of an instant (default: now). */
export function localYmd(d: Date | string = new Date()): Ymd {
  const x = typeof d === "string" ? new Date(d) : d;
  return `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;
}

/** A calendar date ("2026-12-31", or the date part of a longer string) at 00:00 UTC. */
export const utcDate = (ymd: Ymd) => new Date(`${ymd.slice(0, 10)}T00:00:00Z`);

export function addDays(ymd: Ymd, n: number): Ymd {
  const d = utcDate(ymd);
  d.setUTCDate(d.getUTCDate() + n);
  return ymdOfUtc(d);
}

/** Monday of the week that holds `ymd` (weeks start on Monday). */
export const weekStart = (ymd: Ymd): Ymd => addDays(ymd, -((utcDate(ymd).getUTCDay() + 6) % 7));

/** Whole days from `a` to `b` (negative when `b` is earlier). */
export const daysBetween = (a: Ymd, b: Ymd) =>
  Math.round((utcDate(b).getTime() - utcDate(a).getTime()) / DAY_MS);

/** Format a calendar day in the UI language without any time-zone shift. */
export const fmtDay = (ymd: Ymd, opts: Intl.DateTimeFormatOptions = { dateStyle: "medium" }) =>
  fmtDate(utcDate(ymd), { ...opts, timeZone: "UTC" });

/* Months: "YYYY-MM". */
const YM = /^(19|2\d)\d{2}-(0[1-9]|1[0-2])$/;
export const currentYm = () => localYmd().slice(0, 7);
/** The month in the URL, or the current month when it is missing or invalid. */
export const parseYm = (s?: string) => (s && YM.test(s) ? s : currentYm());
export const shiftYm = (ym: string, n: number) =>
  ymdOfUtc(new Date(Date.UTC(Number(ym.slice(0, 4)), Number(ym.slice(5, 7)) - 1 + n, 1))).slice(0, 7);
export const fmtMonth = (ym: string) => fmtDay(`${ym}-01`, { month: "long", year: "numeric" });

/** The weeks (Monday first, 7 days each) that cover the month. */
export function monthGrid(ym: string): Ymd[][] {
  const end = `${shiftYm(ym, 1)}-01`;
  const weeks: Ymd[][] = [];
  for (let d = weekStart(`${ym}-01`); d < end; d = addDays(d, 7)) {
    weeks.push(Array.from({ length: 7 }, (_, i) => addDays(d, i)));
  }
  return weeks;
}

/** Week day names, Monday first: `short` for the header, `long` for screen readers. 2024-01-01 was a Monday. */
export const weekdays = () =>
  Array.from({ length: 7 }, (_, i) => {
    const d = addDays("2024-01-01", i);
    return { short: fmtDay(d, { weekday: "short" }), long: fmtDay(d, { weekday: "long" }) };
  });
