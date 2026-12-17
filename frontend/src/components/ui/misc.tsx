import { splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export function Separator(props: { class?: string; orientation?: "horizontal" | "vertical" }) {
  return <div role="separator" class={cn("shrink-0 bg-border", props.orientation === "vertical" ? "h-full w-px" : "h-px w-full", props.class)} />;
}

export function Skeleton(props: JSX.HTMLAttributes<HTMLDivElement>) {
  const [l, rest] = splitProps(props, ["class"]);
  return <div class={cn("animate-pulse rounded-md bg-accent", l.class)} {...rest} />;
}

export function Progress(props: { value: number; class?: string }) {
  return (
    <div class={cn("relative h-2 w-full overflow-hidden rounded-full bg-primary/20", props.class)}>
      <div class="h-full bg-primary transition-all" style={{ width: `${Math.round(props.value * 100)}%` }} />
    </div>
  );
}
