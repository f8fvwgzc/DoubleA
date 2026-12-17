import { prefs } from "~/stores/prefs";

/*
 * Dates and numbers in the UI language. Reactive when called in JSX (they read prefs.lang).
 * Formatters are cached per language + options, since Intl constructors are slow.
 */
const cache = new Map<string, Intl.DateTimeFormat | Intl.NumberFormat | Intl.RelativeTimeFormat>();
function get<T>(kind: string, make: (l: string) => T, opts?: object): T {
  const key = `${kind}|${prefs.lang}|${JSON.stringify(opts ?? {})}`;
  if (!cache.has(key)) cache.set(key, make(prefs.lang) as never);
  return cache.get(key) as T;
}

const toDate = (d: Date | string | number) => (d instanceof Date ? d : new Date(d));

export const fmtDate = (
  d: Date | string | number,
  opts: Intl.DateTimeFormatOptions = { dateStyle: "medium" },
) => get("d", (l) => new Intl.DateTimeFormat(l, opts), opts).format(toDate(d));

export const fmtDateTime = (d: Date | string | number) =>
  fmtDate(d, { dateStyle: "medium", timeStyle: "short" });

export const fmtNumber = (n: number, opts?: Intl.NumberFormatOptions) =>
  get("n", (l) => new Intl.NumberFormat(l, opts), opts).format(n);

const STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3600],
  ["minute", 60],
  ["second", 1],
];

/** "3 hours ago" / "3 時間前". */
export function fmtRelative(d: Date | string | number, now = Date.now()) {
  const s = Math.round((toDate(d).getTime() - now) / 1000);
  const [unit, size] = STEPS.find(([, n]) => Math.abs(s) >= n) ?? ["second", 1];
  return get("r", (l) => new Intl.RelativeTimeFormat(l, { numeric: "auto" })).format(
    Math.round(s / size),
    unit,
  );
}
