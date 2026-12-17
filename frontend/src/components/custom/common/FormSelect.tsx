import { Select as S } from "@kobalte/core/select";
import { Check, ChevronDown } from "lucide-solid";
import type { Option } from "~/components/ui/select";
import { cn } from "~/lib/utils";

/**
 * The ui/select Select (same markup and styles) for form fields: `id`, `ref`, `aria-invalid` and
 * `aria-describedby` reach the trigger button, so a field error is linked to its control and the
 * first invalid field can be focused. Pair with `<FieldError id=… />`.
 */
export function FormSelect<T extends string | number>(props: {
  options: Option<T>[];
  value: T | undefined | null;
  onChange: (v: T) => void;
  placeholder?: string;
  class?: string;
  id?: string;
  ref?: (el: HTMLButtonElement) => void;
  "aria-label"?: string;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
}) {
  const current = () => props.options.find((o) => o.value === props.value) ?? null;
  return (
    <S<Option<T>>
      options={props.options}
      optionValue={(o) => String(o.value)}
      optionTextValue="label"
      value={current()}
      onChange={(o) => o && props.onChange(o.value)}
      placeholder={props.placeholder}
      itemComponent={(ip) => (
        <S.Item
          item={ip.item}
          class="relative flex w-full cursor-default items-center gap-2 rounded-sm py-1.5 pr-8 pl-2 text-sm outline-none select-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground"
        >
          <S.ItemLabel>{ip.item.rawValue.label}</S.ItemLabel>
          <S.ItemIndicator class="absolute right-2 flex size-3.5 items-center justify-center">
            <Check class="size-4" />
          </S.ItemIndicator>
        </S.Item>
      )}
    >
      <S.Trigger
        ref={(el: HTMLButtonElement) => props.ref?.(el)}
        id={props.id}
        aria-label={props["aria-label"]}
        aria-invalid={props["aria-invalid"] || undefined}
        aria-describedby={props["aria-describedby"]}
        class={cn(
          "flex h-9 w-full items-center justify-between gap-2 rounded-md border border-input bg-transparent px-3 py-2 text-sm whitespace-nowrap shadow-xs outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 data-[placeholder-shown]:text-muted-foreground",
          "aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40",
          props.class,
        )}
      >
        <S.Value<Option<T>>>{(st) => st.selectedOption()?.label}</S.Value>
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
