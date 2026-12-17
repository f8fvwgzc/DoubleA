import { For, Show } from "solid-js";
import type { ModelInfo } from "~/api/types";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { fmtDate } from "~/i18n/format";
import { EFFORTS, effortLabel, isEffort, type Effort } from "~/lib/chat/models";
import { cn } from "~/lib/utils";

export type Draft = { on: boolean; efforts: Effort[]; effort: Effort | null };

/** One model: enable it, pick the reasoning efforts it may use, its default effort, make it the default. */
export function ModelRow(props: {
  model: ModelInfo;
  draft: Draft;
  isDefault: boolean;
  onChange: (d: Draft) => void;
  onDefault: () => void;
}) {
  const d = () => props.draft;
  const released = () => fmtDate(props.model.created * 1000);
  const toggle = (e: Effort) => {
    const efforts = d().efforts.includes(e) ? d().efforts.filter((x) => x !== e) : [...d().efforts, e];
    // In menu order; a level this build does not know (a newer server) is kept, not dropped on save.
    const sorted = [...EFFORTS.filter((x) => efforts.includes(x)), ...efforts.filter((x) => !isEffort(x))];
    const effort = d().effort && sorted.includes(d().effort!) ? d().effort : (sorted[0] ?? null);
    props.onChange({ ...d(), efforts: sorted, effort });
  };
  return (
    <li class="flex flex-col gap-2 px-3 py-2">
      <div class="flex items-center gap-3">
        <input
          type="checkbox"
          aria-label={t("org.models.enable", props.model.id)}
          checked={d().on}
          onChange={(e) =>
            props.onChange({
              ...d(),
              on: e.currentTarget.checked,
              efforts: d().efforts.length ? d().efforts : ["low", "medium", "high"],
              effort: d().effort ?? "medium",
            })
          }
        />
        <code class="text-sm">{props.model.id}</code>
        <span class="text-xs text-muted-foreground">{released()}</span>
        <Show when={d().on}>
          <label class="ml-auto flex items-center gap-1.5 text-xs">
            <input
              type="radio"
              name="default-model"
              checked={props.isDefault}
              onChange={() => props.onDefault()}
            />
            {t("org.models.default")}
          </label>
        </Show>
      </div>
      <Show when={d().on}>
        <div class="flex flex-wrap items-center gap-1.5 pl-7">
          <span class="mr-1 text-xs text-muted-foreground">{t("org.models.reasoning")}</span>
          <For each={EFFORTS}>
            {(e) => (
              <button
                type="button"
                aria-pressed={d().efforts.includes(e)}
                class={cn(
                  "rounded-full border px-2 py-0.5 text-xs",
                  d().efforts.includes(e)
                    ? "border-primary bg-primary text-primary-foreground"
                    : "hover:bg-accent",
                )}
                onClick={() => toggle(e)}
              >
                {effortLabel(e)}
              </button>
            )}
          </For>
          <Show when={d().efforts.length > 1}>
            <Select
              aria-label={t("org.models.defaultEffortFor", props.model.id)}
              class="ml-auto h-7 w-28 text-xs"
              value={d().effort ?? undefined}
              onChange={(v) => props.onChange({ ...d(), effort: v as Effort })}
              options={d().efforts.map((e) => ({
                value: e,
                label: t("org.models.defaultEffort", effortLabel(e)),
              }))}
            />
          </Show>
        </div>
      </Show>
    </li>
  );
}
