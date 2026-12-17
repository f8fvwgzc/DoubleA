import { Select as S } from "@kobalte/core/select";
import { Check, ChevronDown } from "lucide-solid";

/** One choice. A disabled one is listed (e.g. a stored model that is no longer enabled) but cannot be picked. */
export type Choice = { value: string; label: string; disabled?: boolean };

/**
 * The ui/select Select (same markup and styles) with disabled options. Kobalte names the trigger by
 * `aria-labelledby` plus the shown value (a `<label for>` is overridden), so pass the label's id as `labelledBy`.
 * No option may have the value "": Kobalte shows that as no choice. Used by the agent form's Model and Effort.
 */
export function ChoiceSelect(props: {
  options: Choice[];
  value: string;
  onChange: (v: string) => void;
  id?: string;
  /** Id of the visible label: the trigger is read as "<label> <value>". */
  labelledBy?: string;
}) {
  const current = () => props.options.find((o) => o.value === props.value) ?? null;
  return (
    <S<Choice>
      options={props.options}
      optionValue="value"
      optionTextValue="label"
      optionDisabled="disabled"
      value={current()}
      onChange={(o) => o && props.onChange(o.value)}
      itemComponent={(ip) => (
        <S.Item
          item={ip.item}
          class="relative flex w-full cursor-default items-center gap-2 rounded-sm py-1.5 pr-8 pl-2 text-sm outline-none select-none data-[disabled]:opacity-50 data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground"
        >
          <S.ItemLabel>{ip.item.rawValue.label}</S.ItemLabel>
          <S.ItemIndicator class="absolute right-2 flex size-3.5 items-center justify-center">
            <Check class="size-4" />
          </S.ItemIndicator>
        </S.Item>
      )}
    >
      <S.Trigger
        id={props.id}
        aria-labelledby={props.labelledBy}
        class="flex h-9 w-full items-center justify-between gap-2 rounded-md border border-input bg-transparent px-3 py-2 text-sm whitespace-nowrap shadow-xs outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
      >
        <S.Value<Choice> class="truncate">{(st) => st.selectedOption()?.label}</S.Value>
        <S.Icon>
          <ChevronDown class="size-4 opacity-50" />
        </S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content class="relative z-50 max-h-80 min-w-[8rem] overflow-hidden rounded-md border bg-popover text-popover-foreground shadow-md data-[expanded]:animate-in data-[expanded]:fade-in-0">
          <S.Listbox class="max-h-72 overflow-y-auto p-1" />
        </S.Content>
      </S.Portal>
    </S>
  );
}
