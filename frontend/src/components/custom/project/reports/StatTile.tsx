import { Show, type ParentProps } from "solid-js";
import { cn } from "~/lib/utils";

/** A row of stat tiles: a description list, so each label is announced with its value. */
export function StatRow(props: ParentProps<{ class?: string }>) {
  return <dl class={cn("grid grid-cols-2 gap-3 sm:grid-cols-4", props.class)}>{props.children}</dl>;
}

/** Label · value (proportional figures, as a standalone number) · optional hint. */
export function StatTile(props: { label: string; value: string; hint?: string }) {
  return (
    <div class="flex min-w-0 flex-col gap-1 rounded-lg border bg-card px-4 py-3">
      <dt class="truncate text-xs text-muted-foreground">{props.label}</dt>
      <dd class="text-2xl font-semibold tracking-tight">{props.value}</dd>
      <Show when={props.hint}>
        <dd class="truncate text-xs text-muted-foreground" title={props.hint}>
          {props.hint}
        </dd>
      </Show>
    </div>
  );
}
