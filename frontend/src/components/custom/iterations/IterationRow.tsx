import { Show } from "solid-js";
import { Pencil } from "lucide-solid";
import type { Iteration } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { fmtSpan, iterationName } from "~/lib/iterations";
import { cn } from "~/lib/utils";

const TONE: Record<Iteration["state"] & string, string> = {
  current: "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  planned: "text-muted-foreground",
  awaiting_closure: "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  closed: "text-muted-foreground",
};

/** One iteration: name, dates, state, goal, Done x/y; Edit and Review to close for the team's managers. */
export function IterationRow(props: {
  iteration: Iteration;
  canManage: boolean;
  onEdit: () => void;
  onClose: () => void;
}) {
  const it = () => props.iteration;
  const state = () => it().state ?? "planned";
  const total = () => it().issue_count ?? 0;
  const done = () => it().done_count ?? 0;
  return (
    <li class="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 py-3 last:border-b-0 sm:flex-nowrap">
      <div class="flex min-w-0 flex-1 flex-col gap-0.5">
        <div class="flex min-w-0 items-center gap-2">
          <span class="truncate text-sm font-medium">{iterationName(it())}</span>
          <span class="shrink-0 text-sm text-muted-foreground tabular-nums">
            {fmtSpan(it().starts_on, it().ends_on)}
          </span>
          <span class={cn("shrink-0 rounded-full border px-2 py-px text-xs", TONE[state()])}>
            {t(`iterations.item.${state()}`)}
          </span>
        </div>
        <Show when={it().goal}>
          <p class="truncate text-sm text-muted-foreground">{it().goal}</p>
        </Show>
      </div>
      <div class="flex w-32 shrink-0 flex-col gap-1">
        <span class="text-xs text-muted-foreground tabular-nums">
          {t("iterations.item.done", done(), total())}
        </span>
        <progress
          class="h-1.5 w-full appearance-none overflow-hidden rounded-full [&::-moz-progress-bar]:bg-primary [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-primary"
          aria-label={t("iterations.item.done", done(), total())}
          max={total() || 1}
          value={done()}
        />
      </div>
      <div class="flex shrink-0 items-center gap-1">
        <Show when={props.canManage && state() === "awaiting_closure"}>
          <Button size="sm" onClick={() => props.onClose()}>
            {t("iterations.item.close")}
          </Button>
        </Show>
        <Show when={props.canManage && state() !== "closed"}>
          <Button
            size="sm"
            variant="ghost"
            aria-label={t("iterations.item.edit", iterationName(it()))}
            title={t("iterations.item.edit", iterationName(it()))}
            onClick={() => props.onEdit()}
          >
            <Pencil aria-hidden="true" />
          </Button>
        </Show>
      </div>
    </li>
  );
}
