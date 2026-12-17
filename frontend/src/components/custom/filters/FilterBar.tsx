import { For, Show } from "solid-js";
import { t } from "~/i18n";
import { emptyFilter, isEmptyFilter, type WorkFilter } from "~/lib/workFilter";
import { useFilterFields } from "./fields";
import { FilterChip } from "./FilterChip";
import { FilterMenu } from "./FilterMenu";
import { FilterSearch } from "./FilterSearch";
import { valuesOf } from "./ops";

/**
 * Linear-style filters for a work board (R85): the "Filter" menu (hotkey F) with a submenu per field,
 * a text search, one chip per set field ("Status is any of Backlog, Ready", click to edit, × to remove)
 * and "Clear". Controlled: it shows `filter` and reports every change through `onChange`.
 * `teamId` scopes members, labels and iterations to the team; `milestones` are the project's.
 */
export function FilterBar(props: {
  filter: WorkFilter;
  onChange: (f: WorkFilter) => void;
  teamId?: string;
  milestones?: { id: string; name: string }[];
}) {
  const fields = useFilterFields(
    () => props.teamId,
    () => props.milestones,
  );
  const active = () => fields.filter((f) => valuesOf(props.filter, f.key).length > 0);
  let button: HTMLButtonElement | undefined;
  const refocus = () => queueMicrotask(() => button?.focus());
  return (
    <fieldset class="m-0 flex min-h-10 min-w-0 flex-wrap items-center gap-1.5 border-0 p-0 py-1.5">
      <legend class="sr-only">{t("filters.bar")}</legend>
      <FilterMenu
        fields={fields}
        filter={props.filter}
        onChange={props.onChange}
        ref={(el) => (button = el)}
      />
      <FilterSearch value={props.filter.q} onInput={(q) => props.onChange({ ...props.filter, q })} />
      <For each={active()}>
        {(f) => <FilterChip field={f} filter={props.filter} onChange={props.onChange} onRemoved={refocus} />}
      </For>
      <Show when={!isEmptyFilter(props.filter)}>
        <button
          type="button"
          class="h-7 rounded-md px-2 text-xs text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
          aria-label={t("filters.clearLabel")}
          onClick={() => {
            props.onChange(emptyFilter());
            refocus();
          }}
        >
          {t("filters.clear")}
        </button>
      </Show>
    </fieldset>
  );
}
