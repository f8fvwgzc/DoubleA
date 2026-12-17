import type { ParentProps } from "solid-js";
import { Tabs as T } from "@kobalte/core/tabs";
import { cn } from "~/lib/utils";

export const Tabs = T;
export const TabsList = (p: ParentProps<{ class?: string }>) => (
  <T.List class={cn("inline-flex h-9 w-fit items-center justify-center rounded-lg bg-muted p-[3px] text-muted-foreground", p.class)}>{p.children}</T.List>
);
export const TabsTrigger = (p: ParentProps<{ value: string; class?: string }>) => (
  <T.Trigger
    value={p.value}
    class={cn(
      "inline-flex h-[calc(100%-1px)] flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-1 text-sm font-medium whitespace-nowrap transition-[color,box-shadow] data-[selected]:bg-background data-[selected]:text-foreground data-[selected]:shadow-sm",
      p.class,
    )}
  >
    {p.children}
  </T.Trigger>
);
export const TabsContent = (p: ParentProps<{ value: string; class?: string }>) => (
  <T.Content value={p.value} class={cn("flex-1 outline-none", p.class)}>{p.children}</T.Content>
);
