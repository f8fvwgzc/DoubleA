import { For, Show } from "solid-js";
import { Skeleton } from "~/components/ui/misc";
import { rowClass } from "~/config/ui";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

const WIDTHS = ["w-2/3", "w-1/2", "w-3/5", "w-2/5", "w-1/2", "w-3/4", "w-1/3", "w-3/5"];

/** Placeholder rows while the issue list loads for the first time (no IndexedDB copy yet). */
export function IssueListSkeleton(props: { rows?: number }) {
  return (
    <div aria-busy="true" class="flex flex-col">
      <span class="sr-only">{t("issues.list.loading")}</span>
      <div class="flex h-9 items-center gap-2 border-b bg-muted/40 px-4">
        <Skeleton class="size-3.5 rounded-full" />
        <Skeleton class="h-3 w-20" />
      </div>
      <For each={WIDTHS.slice(0, props.rows ?? WIDTHS.length)}>
        {(w) => (
          <div class={cn("flex items-center gap-2 border-b px-4", rowClass())}>
            <Skeleton class="size-3.5" />
            <Skeleton class="h-3 w-14" />
            <Skeleton class="size-3.5 rounded-full" />
            <Skeleton class={cn("h-3", w)} />
            <Skeleton class="ml-auto size-5 rounded-full" />
          </div>
        )}
      </For>
    </div>
  );
}

/** Placeholder columns for the board layout. */
export function IssueBoardSkeleton() {
  return (
    <div aria-busy="true" class="flex h-full gap-3 overflow-hidden p-4">
      <span class="sr-only">{t("issues.list.loading")}</span>
      <For each={[3, 2, 2, 1]}>
        {(cards) => (
          <div class="flex w-72 shrink-0 flex-col gap-2 rounded-lg bg-muted/40 p-2">
            <Skeleton class="m-1 h-3 w-24" />
            <For each={Array.from({ length: cards })}>
              {() => (
                <div class="flex flex-col gap-2 rounded-md border bg-card p-3">
                  <Skeleton class="h-3 w-12" />
                  <Skeleton class="h-3.5 w-4/5" />
                  <Show when={cards > 1}>
                    <Skeleton class="h-3 w-1/3" />
                  </Show>
                </div>
              )}
            </For>
          </div>
        )}
      </For>
    </div>
  );
}
