import type { Edge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/types";
import { cn } from "~/lib/utils";

/**
 * The line where a dragged card will land, like Linear's. `gap` centres it in the space between cards
 * (board); without it the line sits on the row's edge (list).
 */
export function DropIndicator(props: { edge: Edge; gap?: boolean; class?: string }) {
  return (
    <div
      aria-hidden="true"
      class={cn(
        "pointer-events-none absolute inset-x-0 z-20 h-0.5 rounded-full bg-primary",
        props.edge === "top" && (props.gap ? "-top-1" : "top-0 -translate-y-1/2"),
        props.edge === "bottom" && (props.gap ? "-bottom-1" : "bottom-0 translate-y-1/2"),
        props.class,
      )}
    >
      <span class="absolute top-1/2 -left-1 size-2 -translate-y-1/2 rounded-full border-2 border-primary bg-background" />
    </div>
  );
}
