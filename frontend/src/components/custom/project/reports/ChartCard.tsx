import { createUniqueId, Show, type ParentProps } from "solid-js";
import { cn } from "~/lib/utils";

/** A titled report section: the heading names the region for screen readers; the hint says what is counted. */
export function ChartCard(props: ParentProps<{ title: string; hint?: string; class?: string }>) {
  const id = createUniqueId();
  return (
    <section
      aria-labelledby={id}
      class={cn("flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4", props.class)}
    >
      <header class="flex flex-col gap-0.5">
        <h2 id={id} class="text-sm font-medium">
          {props.title}
        </h2>
        <Show when={props.hint}>
          <p class="text-xs text-muted-foreground">{props.hint}</p>
        </Show>
      </header>
      {props.children}
    </section>
  );
}
