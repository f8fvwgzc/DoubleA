import { createMemo, createUniqueId, For, Show } from "solid-js";
import { A } from "@solidjs/router";
import { STATUSES, statusLabel, type Issue, type Status } from "~/api/types";
import { LoadingBlock } from "~/components/custom/common/LoadingBlock";
import { STATUS_COLOR, StatusIcon } from "~/components/custom/issue/StatusIcon";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";

/**
 * The project's issues by status (R85): a thin stacked bar in workflow order and one count per status,
 * Backlog → Canceled. The bar is decoration; the list carries the numbers for screen readers.
 */
export function ProjectStatusSummary(props: { issues: Issue[]; loading: boolean; workHref: string }) {
  const id = createUniqueId();
  const counts = createMemo(() => {
    const m = new Map<Status, number>();
    for (const i of props.issues) m.set(i.status, (m.get(i.status) ?? 0) + 1);
    return m;
  });
  const n = (st: Status) => counts().get(st) ?? 0;
  const total = () => props.issues.length;
  return (
    <section aria-labelledby={id} class="flex flex-col gap-3">
      <div class="flex items-baseline gap-3">
        <h2 id={id} class="text-sm font-medium">
          {t("project.overview.byStatus")}
        </h2>
        <Show when={!props.loading}>
          <span class="text-xs text-muted-foreground tabular-nums">
            {t("project.overview.total", total())}
          </span>
        </Show>
        <A
          href={props.workHref}
          class="ml-auto rounded-sm text-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          {t("project.overview.openBoard")}
        </A>
      </div>
      <Show
        when={!props.loading}
        fallback={
          <LoadingBlock class="flex flex-col gap-3">
            <Skeleton class="h-1.5 w-full" />
            <Skeleton class="h-4 w-2/3" />
          </LoadingBlock>
        }
      >
        <div aria-hidden="true" class="flex h-1.5 w-full gap-px overflow-hidden rounded-full bg-muted">
          <For each={STATUSES}>
            {(st) => (
              <Show when={n(st) > 0}>
                <span style={{ width: `${(n(st) / total()) * 100}%`, background: STATUS_COLOR[st] }} />
              </Show>
            )}
          </For>
        </div>
        <ul class="flex flex-wrap gap-x-5 gap-y-2">
          <For each={STATUSES}>
            {(st) => (
              <li class="flex items-center gap-1.5 text-sm">
                <span aria-hidden="true" class="flex">
                  <StatusIcon status={st} />
                </span>
                <span class="text-muted-foreground">{statusLabel(st)}</span>
                <span class="font-medium tabular-nums" classList={{ "text-muted-foreground": !n(st) }}>
                  {n(st)}
                </span>
              </li>
            )}
          </For>
        </ul>
      </Show>
    </section>
  );
}
