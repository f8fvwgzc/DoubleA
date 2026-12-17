import { createEffect, createSignal, Show } from "solid-js";
import { Trash2 } from "lucide-solid";
import type { Label } from "~/api/types";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";

/**
 * One team label: color, name (saved on Enter or leaving the field), issue count, delete. Read-only rows
 * (workspace labels here) show the same layout without controls.
 */
export function LabelRow(props: {
  label: Label;
  editable: boolean;
  onSave?: (body: { name?: string; color?: string }) => Promise<unknown>;
  onDelete?: () => void;
}) {
  const [name, setName] = createSignal(props.label.name);
  createEffect(() => setName(props.label.name));
  const commit = () => {
    const v = name().trim();
    if (!v) return setName(props.label.name);
    if (v !== props.label.name) props.onSave?.({ name: v }).catch(() => setName(props.label.name));
  };
  return (
    <li class="flex h-10 items-center gap-3 border-b px-1 last:border-b-0">
      <Show
        when={props.editable}
        fallback={
          <span
            aria-hidden="true"
            class="size-3 shrink-0 rounded-full"
            style={{ background: props.label.color }}
          />
        }
      >
        <input
          type="color"
          class="size-5 shrink-0 cursor-pointer rounded-full border-0 bg-transparent p-0 [&::-webkit-color-swatch]:rounded-full [&::-webkit-color-swatch]:border-0 [&::-webkit-color-swatch-wrapper]:p-0"
          aria-label={t("iterations.labels.color", props.label.name)}
          value={props.label.color}
          onChange={(e) => props.onSave?.({ color: e.currentTarget.value })}
        />
      </Show>
      <Show
        when={props.editable}
        fallback={<span class="min-w-0 flex-1 truncate text-sm">{props.label.name}</span>}
      >
        <Input
          class="h-8 min-w-0 flex-1 border-transparent px-2 shadow-none hover:border-input focus-visible:border-input"
          maxLength={80}
          aria-label={t("iterations.labels.rename", props.label.name)}
          value={name()}
          onInput={(e) => setName(e.currentTarget.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.isComposing) e.currentTarget.blur();
            if (e.key === "Escape") setName(props.label.name);
          }}
        />
      </Show>
      <span class="shrink-0 text-xs text-muted-foreground tabular-nums">
        {t("iterations.labels.issues", props.label.issue_count ?? 0)}
      </span>
      <Show when={props.editable}>
        <button
          type="button"
          class="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent hover:text-destructive focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4"
          aria-label={t("iterations.labels.remove", props.label.name)}
          title={t("iterations.labels.remove", props.label.name)}
          onClick={() => props.onDelete?.()}
        >
          <Trash2 />
        </button>
      </Show>
    </li>
  );
}
