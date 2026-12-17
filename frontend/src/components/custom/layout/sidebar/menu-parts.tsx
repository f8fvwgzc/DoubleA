import { Show, type JSX, type ParentProps } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check } from "lucide-solid";

/**
 * Menu parts the ui/ dropdown lacks, on Kobalte directly: a small muted section label (names its group
 * for screen readers) and a radio item (menuitemradio + aria-checked), optional icon, trailing check.
 */
export function MenuLabel(props: ParentProps) {
  return (
    <DM.GroupLabel class="block px-2 pt-1.5 pb-1 text-xs font-medium text-muted-foreground">
      {props.children}
    </DM.GroupLabel>
  );
}

export function MenuRadio(props: {
  value: string;
  icon?: JSX.Element;
  label: string;
  /** Radio items keep the menu open by default (see the change); set when picking leaves the page. */
  closeOnSelect?: boolean;
  /** Language of the label text, for its font and pronunciation. */
  lang?: string;
  /** Hover/focus: warm what selecting this item will load. */
  onWarm?: () => void;
}) {
  return (
    <DM.RadioItem
      value={props.value}
      closeOnSelect={props.closeOnSelect}
      onPointerEnter={() => props.onWarm?.()}
      onFocus={() => props.onWarm?.()}
      class="relative flex cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-accent [&_svg]:size-4 [&_svg]:shrink-0"
    >
      {/* Read the icon once: each `props.icon` read would build a new element. */}
      <Show when={props.icon}>
        {(icon) => (
          <span aria-hidden="true" class="flex text-muted-foreground">
            {icon()}
          </span>
        )}
      </Show>
      <DM.ItemLabel lang={props.lang} class="flex-1 truncate">
        {props.label}
      </DM.ItemLabel>
      <DM.ItemIndicator class="ml-auto flex">
        <Check />
      </DM.ItemIndicator>
    </DM.RadioItem>
  );
}
