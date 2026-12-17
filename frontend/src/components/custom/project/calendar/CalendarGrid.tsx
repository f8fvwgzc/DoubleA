import { For } from "solid-js";
import { CalendarDay } from "./CalendarDay";
import { fmtMonth, localYmd, monthGrid, weekdays, type Ymd } from "./dates";
import type { CalEntry } from "./entries";

/**
 * Month grid, weeks start on Monday. A real table: the caption names the month, column headers name the
 * week days, and each cell starts with its full date, so screen readers can move cell by cell with context.
 */
export function CalendarGrid(props: { ym: string; days: Map<Ymd, CalEntry[]> }) {
  const weeks = () => monthGrid(props.ym);
  const today = localYmd();
  return (
    <div class="overflow-x-auto">
      <table class="w-full min-w-[46rem] table-fixed border-collapse">
        <caption class="sr-only">{fmtMonth(props.ym)}</caption>
        <thead>
          <tr>
            <For each={weekdays()}>
              {(w) => (
                <th
                  scope="col"
                  abbr={w.long}
                  class="border-b px-2 py-1.5 text-right text-xs font-medium text-muted-foreground"
                >
                  {w.short}
                </th>
              )}
            </For>
          </tr>
        </thead>
        <tbody>
          <For each={weeks()}>
            {(week) => (
              <tr>
                <For each={week}>
                  {(day) => (
                    <CalendarDay
                      day={day}
                      inMonth={day.startsWith(props.ym)}
                      today={day === today}
                      entries={props.days.get(day) ?? []}
                    />
                  )}
                </For>
              </tr>
            )}
          </For>
        </tbody>
      </table>
    </div>
  );
}
