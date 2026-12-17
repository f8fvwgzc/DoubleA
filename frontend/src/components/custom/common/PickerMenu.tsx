import { For, type JSX } from "solid-js";
import { Check } from "lucide-solid";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { cn } from "~/lib/utils";

export type PickerOption<T> = { value: T; label: string; icon?: JSX.Element; hint?: string };

/**
 * One dropdown for every issue property (status, priority, assignee, estimate, project…).
 * `valueLabel` is the current value in words: the trigger's aria-label replaces its content (icons,
 * visible text), so the name must carry it ("Change status: In Progress").
 */
export function PickerMenu<T>(props: {
  value: T;
  options: PickerOption<T>[];
  onPick: (v: T) => void;
  trigger: JSX.Element;
  label: string;
  valueLabel?: string;
  disabled?: boolean;
  class?: string;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={props.valueLabel ? `${props.label}: ${props.valueLabel}` : props.label}
        disabled={props.disabled}
        onClick={(e: MouseEvent) => e.stopPropagation()}
        class={cn(
          "inline-flex items-center gap-1.5 rounded px-1 py-0.5 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-default disabled:hover:bg-transparent",
          props.class,
        )}
      >
        {props.trigger}
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-52">
        <div class="px-2 py-1 text-xs text-muted-foreground">{props.label}</div>
        <For each={props.options}>
          {(o) => (
            <DropdownMenuItem onSelect={() => props.onPick(o.value)}>
              {o.icon}
              <span class="flex-1 truncate">{o.label}</span>
              {o.hint && <span class="text-xs text-muted-foreground">{o.hint}</span>}
              {o.value === props.value && <Check class="opacity-60" />}
            </DropdownMenuItem>
          )}
        </For>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
