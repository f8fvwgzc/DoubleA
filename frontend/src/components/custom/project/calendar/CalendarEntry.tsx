import { Show } from "solid-js";
import { A } from "@solidjs/router";
import { Flag } from "lucide-solid";
import { isClosed } from "~/api/types";
import { StatusIcon } from "~/components/custom/issue/StatusIcon";
import { t } from "~/i18n";
import { issueUrl } from "~/lib/links";
import { cn } from "~/lib/utils";
import type { CalEntry } from "./entries";

const chip =
  "flex min-w-0 items-center gap-1 rounded-sm px-1 py-0.5 text-xs leading-4 outline-none focus-visible:ring-2 focus-visible:ring-ring/50";

/** Linear's milestone diamond, drawn in the current text color. */
function Diamond() {
  return (
    <svg viewBox="0 0 14 14" class="size-3 shrink-0" aria-hidden="true">
      <path d="M7 1.5 12.5 7 7 12.5 1.5 7Z" fill="none" stroke="currentColor" stroke-width="1.5" />
    </svg>
  );
}

/** One line in a calendar day: an issue chip (links to the issue) or a milestone / project target marker. */
export function CalendarEntry(props: { entry: CalEntry }) {
  const issue = () => (props.entry.kind === "issue" ? props.entry.issue : undefined);
  const marker = () => (props.entry.kind === "issue" ? undefined : props.entry);
  return (
    <Show
      when={issue()}
      fallback={
        <Show when={marker()}>
          {(m) => (
            <div class={cn(chip, "bg-muted font-medium text-muted-foreground")} title={m().name}>
              <Show
                when={m().kind === "milestone"}
                fallback={<Flag class="size-3 shrink-0" aria-hidden="true" />}
              >
                <Diamond />
                <span class="sr-only">{t("insights.calendar.milestone")}:</span>
              </Show>
              <span class="truncate">
                {m().kind === "milestone" ? m().name : t("insights.calendar.target")}
              </span>
            </div>
          )}
        </Show>
      }
    >
      {(i) => (
        <A
          href={issueUrl(i().identifier)}
          class={cn(chip, "hover:bg-accent")}
          title={`${i().identifier} ${i().title}`}
        >
          <StatusIcon status={i().status} class="size-3 shrink-0" />
          <span class="shrink-0 text-muted-foreground tabular-nums">{i().identifier}</span>
          <span
            class={cn(
              "truncate",
              isClosed(i().status) && "text-muted-foreground",
              i().status === "Canceled" && "line-through",
            )}
          >
            {i().title}
          </span>
        </A>
      )}
    </Show>
  );
}
