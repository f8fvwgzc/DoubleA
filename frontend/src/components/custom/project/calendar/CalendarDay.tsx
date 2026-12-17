import { createSignal, For, Show } from "solid-js";
import { cn } from "~/lib/utils";
import { t } from "~/i18n";
import { CalendarEntry } from "./CalendarEntry";
import { fmtDay, type Ymd } from "./dates";
import type { CalEntry } from "./entries";

/** Lines a day shows before "+N more" (the last visible line becomes the "+N more" button). */
const VISIBLE = 3;

/**
 * One day cell (a table cell, so screen readers get the week day from the column header). The cell starts
 * with its full date for screen readers; today is marked with `aria-current="date"`.
 */
export function CalendarDay(props: { day: Ymd; inMonth: boolean; today: boolean; entries: CalEntry[] }) {
  const [open, setOpen] = createSignal(false);
  const crowded = () => props.entries.length > VISIBLE;
  const shown = () => (crowded() && !open() ? props.entries.slice(0, VISIBLE - 1) : props.entries);
  const hidden = () => props.entries.length - shown().length;
  const full = () => fmtDay(props.day, { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  return (
    <td
      aria-current={props.today ? "date" : undefined}
      class={cn("h-28 border-r border-b p-1 align-top last:border-r-0", !props.inMonth && "bg-muted/40")}
    >
      <time datetime={props.day} class="sr-only">
        {full()}
      </time>
      <div class="flex min-w-0 flex-col gap-0.5">
        <span class="flex justify-end px-0.5 pb-0.5" aria-hidden="true">
          <span
            class={cn(
              "inline-flex size-6 items-center justify-center rounded-full text-xs tabular-nums",
              props.today && "bg-primary font-semibold text-primary-foreground",
              !props.today && !props.inMonth && "text-muted-foreground/60",
              !props.today && props.inMonth && "text-muted-foreground",
            )}
          >
            {Number(props.day.slice(8, 10))}
          </span>
        </span>
        <Show when={props.entries.length > 0}>
          <ul class={cn("flex min-w-0 flex-col gap-0.5", !props.inMonth && "opacity-60")}>
            <For each={shown()}>
              {(e) => (
                <li class="min-w-0">
                  <CalendarEntry entry={e} />
                </li>
              )}
            </For>
          </ul>
          <Show when={crowded()}>
            <button
              type="button"
              class="self-start rounded-sm px-1 py-0.5 text-xs text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
              aria-expanded={open()}
              aria-label={open() ? undefined : t("insights.calendar.moreLabel", hidden(), full())}
              onClick={() => setOpen((v) => !v)}
            >
              {open() ? t("insights.calendar.less") : t("insights.calendar.more", hidden())}
            </button>
          </Show>
        </Show>
      </div>
    </td>
  );
}
