import { For, Match, Show, Switch, type ParentProps } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check, RefreshCw } from "lucide-solid";
import { t } from "~/i18n";
import type { WorkFilter } from "~/lib/workFilter";
import type { FilterField } from "./fields";
import { isMulti, toggled, valuesOf } from "./ops";

/** A row of the filter menus (Kobalte items the ui/ dropdown lacks). */
export const filterItem =
  "group relative flex cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-accent data-[expanded]:bg-accent data-[disabled]:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0";
/** The popover around a field's items (submenu or a chip's menu). */
export const filterPanel =
  "z-50 max-h-80 w-60 overflow-y-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md outline-none";

const Note = (p: ParentProps) => <p class="px-2 py-1.5 text-xs text-muted-foreground">{p.children}</p>;

/**
 * One field's values as checkable menu items. Multi-select fields show a checkbox on the left and keep
 * the menu open; milestone and iteration pick one value and close (picking it again clears it).
 */
export function FieldItems(props: {
  field: FilterField;
  filter: WorkFilter;
  onChange: (f: WorkFilter) => void;
}) {
  const multi = () => isMulti(props.field.key);
  const values = () => valuesOf(props.filter, props.field.key);
  return (
    <DM.Group>
      <DM.GroupLabel class="px-2 py-1 text-xs text-muted-foreground">{props.field.label()}</DM.GroupLabel>
      <Switch>
        <Match when={props.field.state() === "error"}>
          <Note>{t("filters.loadFailed")}</Note>
          <DM.Item class={filterItem} closeOnSelect={false} onSelect={() => props.field.retry?.()}>
            <RefreshCw class="text-muted-foreground" />
            <DM.ItemLabel>{t("common.retry")}</DM.ItemLabel>
          </DM.Item>
        </Match>
        <Match when={props.field.state() === "loading" && props.field.options().length === 0}>
          <Note>{t("common.loading")}</Note>
        </Match>
        <Match when={props.field.options().length === 0}>
          <Note>{props.field.empty()}</Note>
        </Match>
        <Match when={true}>
          <For each={props.field.options()}>
            {(o) => (
              <DM.CheckboxItem
                class={filterItem}
                closeOnSelect={!multi()}
                checked={values().includes(o.value)}
                onChange={(on) => props.onChange(toggled(props.filter, props.field.key, o.value, on))}
              >
                <Show when={multi()}>
                  <span
                    aria-hidden="true"
                    class="flex size-3.5 shrink-0 items-center justify-center rounded-[3px] border border-muted-foreground/40 group-data-[checked]:border-primary group-data-[checked]:bg-primary"
                  >
                    <DM.ItemIndicator class="flex text-primary-foreground">
                      <Check class="!size-3" />
                    </DM.ItemIndicator>
                  </span>
                </Show>
                {o.icon?.()}
                <DM.ItemLabel class="flex-1 truncate">{o.label}</DM.ItemLabel>
                <Show when={o.hint}>
                  <span class="text-xs text-muted-foreground">{o.hint}</span>
                </Show>
                <Show when={!multi()}>
                  <DM.ItemIndicator class="flex">
                    <Check class="opacity-60" />
                  </DM.ItemIndicator>
                </Show>
              </DM.CheckboxItem>
            )}
          </For>
        </Match>
      </Switch>
    </DM.Group>
  );
}
