import { Show } from "solid-js";
import { cn } from "~/lib/utils";
import { BrandMark } from "../../chrome/Brand";

const COLORS = ["#4f46e5", "#2563eb", "#0891b2", "#059669", "#d97706", "#db2777", "#7c3aed", "#dc2626"];
const colorFor = (s: string) => COLORS[[...s].reduce((a, c) => a + c.charCodeAt(0), 0) % COLORS.length];

/** Workspace logo: a colored tile with the name's first letter; the DoubleA mark when there is no name. */
export function WorkspaceTile(props: { name?: string | null; class?: string }) {
  return (
    <Show when={props.name?.trim()} fallback={<BrandMark class={cn("size-5", props.class)} />}>
      {(name) => (
        <span
          aria-hidden="true"
          class={cn(
            "flex size-5 shrink-0 items-center justify-center rounded-md text-[10px] leading-none font-semibold text-white",
            props.class,
          )}
          style={{ "background-color": colorFor(name()) }}
        >
          {[...name()][0].toUpperCase()}
        </span>
      )}
    </Show>
  );
}
