import type { ParentProps } from "solid-js";

export const Kbd = (p: ParentProps) => (
  <kbd class="rounded border bg-muted px-1 font-mono text-[10px] text-muted-foreground">{p.children}</kbd>
);
