import { For, Show } from "solid-js";
import { A } from "@solidjs/router";
import { isTemp } from "~/api/cache";
import type { Issue, Status } from "~/api/types";
import { rowClass, ui } from "~/config/ui";
import { t } from "~/i18n";
import { fmtDate, fmtDateTime } from "~/i18n/format";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { AssigneeMenu, EstimateMenu, PriorityMenu, StatusMenu } from "./IssueMenus";

/** One Linear-style row. Columns come from the UI config (Settings → Columns). */
export function IssueRow(props: {
  issue: Issue;
  draggable?: boolean;
  /** A new status was picked from the row's status menu (the board list moves focus with the row). */
  onStatusPick?: (status: Status) => void;
}) {
  const s = useSession();
  const l = useLookup();
  // Still being created: no server id or identifier yet, so no link, drag or menus until it is saved.
  const pending = () => isTemp(props.issue.id);
  return (
    <div
      class={cn(
        "group flex items-center gap-2 border-b px-4 text-sm hover:bg-accent/50",
        rowClass(),
        pending() && "opacity-60",
      )}
      draggable={props.draggable && !pending()}
      onDragStart={(e) => e.dataTransfer?.setData("text/issue-id", props.issue.id)}
    >
      <PriorityMenu issue={props.issue} disabled={s.readOnly() || pending()} />
      <span class="w-16 shrink-0 text-xs text-muted-foreground tabular-nums">{props.issue.identifier}</span>
      <StatusMenu issue={props.issue} disabled={s.readOnly() || pending()} onPick={props.onStatusPick} />
      <Show when={!pending()} fallback={<span class="min-w-0 flex-1 truncate">{props.issue.title}</span>}>
        <A href={`/issue/${props.issue.identifier}`} class="min-w-0 flex-1 truncate">
          {props.issue.title}
        </A>
      </Show>
      <Show when={props.issue.task_count > 0}>
        <span
          class="text-xs text-muted-foreground tabular-nums"
          title={t("issues.list.tasks", props.issue.task_done, props.issue.task_count)}
        >
          {props.issue.task_done}/{props.issue.task_count}
        </span>
      </Show>
      <Show when={ui.columns.labels}>
        <div class="hidden gap-1 md:flex">
          <For each={props.issue.labels}>
            {(lb) => (
              <span class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs">
                <span class="size-2 rounded-full" style={{ background: lb.color }} />
                {lb.name}
              </span>
            )}
          </For>
        </div>
      </Show>
      <Show when={ui.columns.project}>
        <span class="hidden w-28 truncate text-xs text-muted-foreground lg:block">
          {l.project(props.issue.project_id)?.name}
        </span>
      </Show>
      <Show when={ui.columns.estimate}>
        <EstimateMenu issue={props.issue} disabled={s.readOnly() || pending()} />
      </Show>
      <Show when={ui.columns.updated}>
        <time
          datetime={props.issue.updated_at}
          title={fmtDateTime(props.issue.updated_at)}
          class="hidden w-16 text-right text-xs text-muted-foreground sm:block"
        >
          {fmtDate(props.issue.updated_at, { month: "short", day: "numeric" })}
        </time>
      </Show>
      <Show when={ui.columns.assignee}>
        <AssigneeMenu issue={props.issue} disabled={s.readOnly() || pending()} />
      </Show>
    </div>
  );
}
