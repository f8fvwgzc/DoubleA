import { Show } from "solid-js";
import { cn } from "~/lib/utils";

const COLORS = ["#6366f1", "#ec4899", "#f59e0b", "#22c55e", "#06b6d4", "#8b5cf6", "#ef4444", "#14b8a6"];
const colorFor = (s: string) => COLORS[[...s].reduce((a, c) => a + c.charCodeAt(0), 0) % COLORS.length];
const initials = (name: string) =>
  name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

/** Round initials avatar; an empty dashed circle when nobody is set. */
export function Avatar(props: { name?: string | null; size?: "xs" | "sm" | "md"; class?: string }) {
  const size = () =>
    ({ xs: "size-4 text-[8px]", sm: "size-5 text-[9px]", md: "size-7 text-[11px]" })[props.size ?? "sm"];
  return (
    <Show
      when={props.name}
      fallback={
        <span
          class={cn(
            "inline-block rounded-full border border-dashed border-muted-foreground/50",
            size(),
            props.class,
          )}
        />
      }
    >
      {(name) => (
        <span
          title={name()}
          class={cn(
            "inline-flex shrink-0 items-center justify-center rounded-full font-semibold text-white",
            size(),
            props.class,
          )}
          style={{ "background-color": colorFor(name()) }}
        >
          {initials(name())}
        </span>
      )}
    </Show>
  );
}
