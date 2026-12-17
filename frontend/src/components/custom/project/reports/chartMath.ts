/** Small helpers for the hand-drawn SVG charts (no chart library). */

/** Clean y-axis ticks from 0: steps of 1, 2 or 5 × 10^k, at most `max` intervals. */
export function niceTicks(top: number, max = 4): number[] {
  const hi = Math.max(1, top);
  const pow = 10 ** Math.floor(Math.log10(hi / max));
  const step =
    [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= 1 && hi / s <= max) ?? Math.max(1, pow * 10);
  const ticks: number[] = [];
  for (let v = 0; v < hi + step; v += step) ticks.push(v);
  return ticks;
}

/**
 * A column with a 4px rounded data end and a square foot on the baseline (mark spec).
 * `x, y` = top-left, `w, h` = size. Nothing is drawn for a zero.
 */
export function columnPath(x: number, y: number, w: number, h: number): string {
  if (h <= 0 || w <= 0) return "";
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
