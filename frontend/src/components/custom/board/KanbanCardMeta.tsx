import { For, Show } from "solid-js";
import { CalendarDays, ListChecks, Triangle } from "lucide-solid";
import { estimateLabel, isClosed, type Issue } from "~/api/types";
import { t } from "~/i18n";
import { fmtDate } from "~/i18n/format";
import { useLookup } from "~/lib/lookup";
import { cn } from "~/lib/utils";
import { PriorityMenu, StatusMenu } from "../issue/IssueMenus";
import { followMove } from "./followFocus";

const chip = "inline-flex h-5 items-center gap-1 rounded border px-1.5 text-xs text-muted-foreground";
const MAX_LABELS = 2;

/** A "YYYY-MM-DD" due date as a local day (new Date() would read it as UTC midnight). */
const day = (d: string) => {
  const [y, m, n] = d.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, n);
};
const today = () => {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
};

/**
 * The card's footer: status and priority pickers, labels, estimate, due date and task progress. A status
 * picked here moves the card to another column; focus follows it (followFocus).
 */
export function KanbanCardMeta(props: { issue: Issue; locked: boolean }) {
  const l = useLookup();
  const estimate = () => estimateLabel(l.team(props.issue.team_id), props.issue.estimate);
  const due = () => (props.issue.due_date ? day(props.issue.due_date) : null);
  const overdue = () => !!due() && due()! < today() && !isClosed(props.issue.status);
  const extra = () => props.issue.labels.slice(MAX_LABELS);
  const extraNames = () =>
    extra()
      .map((x) => x.name)
      .join(t("filters.sep"));
  return (
    <div class="flex flex-wrap items-center gap-1">
      {/* z-10: above the card's stretched link, so the pickers stay clickable. */}
      <span class="relative z-10 flex items-center">
        <StatusMenu issue={props.issue} disabled={props.locked} onPick={() => followMove(props.issue.id)} />
        <PriorityMenu issue={props.issue} disabled={props.locked} />
      </span>
      <For each={props.issue.labels.slice(0, MAX_LABELS)}>
        {(lb) => (
          <span class={cn(chip, "max-w-28")}>
            <span class="size-2 shrink-0 rounded-full" style={{ background: lb.color }} />
            <span class="truncate">{lb.name}</span>
          </span>
        )}
      </For>
      <Show when={extra().length > 0}>
        {/* z-10 like the pickers, so its tooltip (the hidden names) shows; screen readers get the names. */}
        <span class={cn(chip, "relative z-10")} title={extraNames()}>
          <span aria-hidden="true">{t("board.moreLabels", extra().length)}</span>
          <span class="sr-only">{t("board.moreLabelsSr", extraNames())}</span>
        </span>
      </Show>
      <Show when={estimate()}>
        <span class={chip} title={t("board.estimate", estimate())}>
          <Triangle class="size-3" aria-hidden="true" />
          <span class="sr-only">{t("board.estimate", estimate())}</span>
          <span aria-hidden="true">{estimate()}</span>
        </span>
      </Show>
      <Show when={due()}>
        {(d) => (
          <span class={cn(chip, overdue() && "border-destructive/40 text-destructive")}>
            <CalendarDays class="size-3" aria-hidden="true" />
            <time datetime={props.issue.due_date!}>
              <span class="sr-only">
                {overdue() ? t("board.overdue", fmtDate(d())) : t("board.due", fmtDate(d()))}
              </span>
              <span aria-hidden="true">{fmtDate(d(), { month: "short", day: "numeric" })}</span>
            </time>
          </span>
        )}
      </Show>
      <Show when={props.issue.task_count > 0}>
        <span class={chip} title={t("board.tasks", props.issue.task_done, props.issue.task_count)}>
          <ListChecks class="size-3" aria-hidden="true" />
          <span class="sr-only">{t("board.tasks", props.issue.task_done, props.issue.task_count)}</span>
          <span aria-hidden="true" class="tabular-nums">
            {props.issue.task_done}/{props.issue.task_count}
          </span>
        </span>
      </Show>
    </div>
  );
}
