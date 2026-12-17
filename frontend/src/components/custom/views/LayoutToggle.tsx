import { For, type Component } from "solid-js";
import { Kanban, List } from "lucide-solid";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

type Layout = "board" | "list";
const OPTIONS: { value: Layout; icon: Component<{ class?: string }>; label: () => string }[] = [
  { value: "board", icon: Kanban, label: () => t("views.layout.board") },
  { value: "list", icon: List, label: () => t("views.layout.list") },
];

/** Board / List switch of a work board (R85): two icon buttons, the current one pressed. */
export function LayoutToggle(props: { value: Layout; onChange: (v: Layout) => void }) {
  return (
    <fieldset class="m-0 inline-flex min-w-0 items-center gap-0.5 rounded-md border p-0.5">
      <legend class="sr-only">{t("views.layout.label")}</legend>
      <For each={OPTIONS}>
        {(o) => (
          <button
            type="button"
            aria-pressed={props.value === o.value}
            aria-label={o.label()}
            title={o.label()}
            onClick={() => props.onChange(o.value)}
            class={cn(
              "inline-flex size-6 items-center justify-center rounded-[5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
              props.value === o.value && "bg-accent text-foreground shadow-xs",
            )}
          >
            <o.icon class="size-3.5" />
          </button>
        )}
      </For>
    </fieldset>
  );
}
