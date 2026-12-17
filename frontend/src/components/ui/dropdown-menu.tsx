import type { ParentProps } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { cn } from "~/lib/utils";

export const DropdownMenu = DM;
export const DropdownMenuTrigger = DM.Trigger;

export function DropdownMenuContent(props: ParentProps<{ class?: string }>) {
  return (
    <DM.Portal>
      <DM.Content class={cn("z-50 min-w-[10rem] overflow-hidden rounded-md border bg-popover p-1 text-popover-foreground shadow-md data-[expanded]:animate-in data-[expanded]:fade-in-0", props.class)}>
        {props.children}
      </DM.Content>
    </DM.Portal>
  );
}

export function DropdownMenuItem(props: ParentProps<{ class?: string; onSelect?: () => void; disabled?: boolean }>) {
  return (
    <DM.Item
      onSelect={props.onSelect}
      disabled={props.disabled}
      class={cn("relative flex cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-accent data-[disabled]:opacity-50 [&_svg]:size-4", props.class)}
    >
      {props.children}
    </DM.Item>
  );
}

export const DropdownMenuLabel = (p: ParentProps) => <div class="px-2 py-1.5 text-sm font-medium">{p.children}</div>;
export const DropdownMenuSeparator = () => <DM.Separator class="-mx-1 my-1 h-px bg-border" />;
