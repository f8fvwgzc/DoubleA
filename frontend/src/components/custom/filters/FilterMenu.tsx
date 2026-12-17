import { createSignal, For, Show } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { ChevronRight, ListFilter } from "lucide-solid";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { useHotkeys } from "~/lib/hotkeys";
import type { WorkFilter } from "~/lib/workFilter";
import type { FilterField } from "./fields";
import { FieldItems, filterItem, filterPanel } from "./FieldItems";
import { valuesOf } from "./ops";

/** Focus is in a dialog or an open menu or list: "f" belongs to it there. */
const inLayer = (e: KeyboardEvent) =>
  e.target instanceof Element &&
  !!e.target.closest("[role=dialog], [role=alertdialog], [role=menu], [role=listbox]");

/**
 * Linear's "Filter" button (hotkey F): a menu with one submenu per field, each with checkable values.
 * `ref` gets the button, so the bar can put focus back on it after a chip is removed.
 */
export function FilterMenu(props: {
  fields: FilterField[];
  filter: WorkFilter;
  onChange: (f: WorkFilter) => void;
  ref?: (el: HTMLButtonElement) => void;
}) {
  const [open, setOpen] = createSignal(false);
  useHotkeys({ f: (e) => !inLayer(e) && setOpen(true) });
  return (
    <DropdownMenu open={open()} onOpenChange={setOpen}>
      <DropdownMenuTrigger
        ref={props.ref}
        aria-keyshortcuts="F"
        title={t("filters.hint")}
        class="inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-xs text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 data-[expanded]:bg-accent data-[expanded]:text-foreground"
      >
        <ListFilter class="size-3.5" />
        <span>{t("filters.filter")}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-52">
        <DM.Group>
          <DM.GroupLabel class="px-2 py-1 text-xs text-muted-foreground">
            {t("filters.menuLabel")}
          </DM.GroupLabel>
          <For each={props.fields}>
            {(f) => {
              const count = () => valuesOf(props.filter, f.key).length;
              return (
                <DM.Sub overlap gutter={4} shift={-6}>
                  <DM.SubTrigger class={filterItem}>
                    <span class="flex text-muted-foreground">{f.icon()}</span>
                    <span class="flex-1 truncate">{f.label()}</span>
                    <Show when={count() > 0}>
                      <span class="text-xs text-muted-foreground tabular-nums">
                        <span aria-hidden="true">{count()}</span>
                        <span class="sr-only">{t("filters.selected", count())}</span>
                      </span>
                    </Show>
                    <ChevronRight class="text-muted-foreground" />
                  </DM.SubTrigger>
                  <DM.Portal>
                    <DM.SubContent class={filterPanel}>
                      <FieldItems field={f} filter={props.filter} onChange={props.onChange} />
                    </DM.SubContent>
                  </DM.Portal>
                </DM.Sub>
              );
            }}
          </For>
        </DM.Group>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
