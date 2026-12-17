import { createUniqueId, For, Show } from "solid-js";
import { Kanban, List, Search } from "lucide-solid";
import { t } from "~/i18n";
import type { WorkFilter } from "~/lib/workFilter";
import type { WorkLayout } from "~/stores/prefs";
import { useFilterFields, useValueName } from "../filters/fields";
import { valuesOf } from "../filters/ops";

const chip =
  "inline-flex h-6 max-w-full min-w-0 items-center gap-1 rounded-md border bg-background px-1.5 [&_svg]:size-3.5 [&_svg]:shrink-0";

/**
 * What "Add view" saves, read-only: the layout, then each active filter ("Status: Backlog, Ready") and the
 * text, or "No filters". It is what the board shows now, so adding a view from a saved view copies it.
 */
export function ViewSummary(props: {
  filter: WorkFilter;
  layout: WorkLayout;
  teamId: string;
  milestones?: { id: string; name: string }[];
}) {
  const id = createUniqueId();
  const fields = useFilterFields(
    () => props.teamId,
    () => props.milestones,
  );
  const name = useValueName();
  const active = () =>
    fields
      .map((field) => ({ field, values: valuesOf(props.filter, field.key) }))
      .filter((x) => x.values.length > 0);
  const q = () => props.filter.q.trim();
  return (
    <div class="flex flex-col gap-1.5">
      <p id={id} class="text-sm font-medium">
        {t("views.dialog.saves")}
      </p>
      <ul aria-labelledby={id} class="flex flex-wrap gap-1.5 text-xs">
        <li class={chip}>
          {props.layout === "board" ? <Kanban aria-hidden="true" /> : <List aria-hidden="true" />}
          {t("views.dialog.layoutIs", t(`views.layout.${props.layout}`))}
        </li>
        <For each={active()}>
          {(x) => (
            <li class={chip}>
              <span aria-hidden="true" class="flex text-muted-foreground">
                {x.field.icon()}
              </span>
              <span class="truncate">
                {x.field.label()}: {x.values.map((v) => name(x.field, v)).join(t("filters.sep"))}
              </span>
            </li>
          )}
        </For>
        <Show when={q()}>
          <li class={chip}>
            <Search aria-hidden="true" class="text-muted-foreground" />
            <span class="truncate">{t("views.dialog.textIs", q())}</span>
          </li>
        </Show>
        <Show when={active().length === 0 && !q()}>
          <li class="flex h-6 items-center text-muted-foreground">{t("views.dialog.noFilters")}</li>
        </Show>
      </ul>
    </div>
  );
}
