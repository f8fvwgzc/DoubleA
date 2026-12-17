import { For } from "solid-js";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { fmtDay } from "../calendar/dates";
import type { Week } from "./stats";

/** The chart's table view (every value without hovering), behind a native disclosure. Newest week first. */
export function WeeklyTable(props: { weeks: Week[] }) {
  const cell = "px-2 py-1 text-right tabular-nums";
  return (
    <details class="text-xs">
      <summary class="w-fit cursor-pointer rounded-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50">
        {t("insights.reports.table")}
      </summary>
      <table class="mt-2 w-full max-w-md">
        <caption class="sr-only">{t("insights.reports.weekly")}</caption>
        <thead class="text-muted-foreground">
          <tr class="border-b">
            <th scope="col" class="px-2 py-1 text-left font-medium">
              {t("insights.reports.week")}
            </th>
            <th scope="col" class={`${cell} font-medium`}>
              {t("insights.reports.created")}
            </th>
            <th scope="col" class={`${cell} font-medium`}>
              {t("insights.reports.completed")}
            </th>
          </tr>
        </thead>
        <tbody>
          <For each={props.weeks.toReversed()}>
            {(w) => (
              <tr class="border-b last:border-b-0">
                <th scope="row" class="px-2 py-1 text-left font-normal">
                  <time datetime={w.start}>{fmtDay(w.start)}</time>
                </th>
                <td class={cell}>{fmtNumber(w.created)}</td>
                <td class={cell}>{fmtNumber(w.completed)}</td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </details>
  );
}
