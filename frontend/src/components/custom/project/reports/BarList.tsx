import { For, type JSX } from "solid-js";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";

export type BarRow = {
  key: string;
  /** Drawn before the name, hidden from screen readers (the name says it). */
  icon: () => JSX.Element;
  name: string;
  value: number;
};

/** One data color for every bar (single series): categorical slot 1, stepped for the dark surface. */
export const BAR_FILL = "bg-[#257de0] dark:bg-[#338ced]";

/**
 * Horizontal bars on one baseline, one hue (the label's icon carries identity), the count at the tip.
 * A semantic list, so screen readers read "name, count, share"; the share also shows on hover.
 * Bars are 10px thick with a 4px rounded data end and a square baseline; a zero draws nothing.
 */
export function BarList(props: { rows: BarRow[]; total: number; label: string }) {
  const max = () => Math.max(1, ...props.rows.map((r) => r.value));
  const pct = (v: number) => fmtNumber(props.total ? v / props.total : 0, { style: "percent" });
  return (
    <ul class="flex flex-col" aria-label={props.label}>
      <For each={props.rows}>
        {(r) => (
          <li
            class="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_2.5rem] items-center gap-3 rounded-md px-1.5 py-1 text-sm hover:bg-accent/50"
            title={t("insights.reports.share", r.name, r.value, pct(r.value))}
          >
            <span class="flex min-w-0 items-center gap-2">
              <span aria-hidden="true" class="flex shrink-0 text-muted-foreground">
                {r.icon()}
              </span>
              <span class="truncate">{r.name}</span>
            </span>
            <span class="h-2.5 border-l border-muted-foreground/30" aria-hidden="true">
              <span
                class={`block h-full rounded-r-[4px] ${BAR_FILL}`}
                style={{ width: `${(r.value / max()) * 100}%` }}
              />
            </span>
            <span class="text-right text-xs text-muted-foreground tabular-nums">
              {fmtNumber(r.value)}
              <span class="sr-only">, {pct(r.value)}</span>
            </span>
          </li>
        )}
      </For>
    </ul>
  );
}
