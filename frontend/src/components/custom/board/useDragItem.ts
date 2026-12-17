import { draggable, dropTargetForElements } from "@atlaskit/pragmatic-drag-and-drop/adapter/element-adapter";
import { combine } from "@atlaskit/pragmatic-drag-and-drop/combine";
import { attachClosestEdge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge/attach-closest-edge";
import { extractClosestEdge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge/extract-closest-edge";
import type { Edge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/types";
import { createEffect, createMemo, createSignal, onCleanup, untrack } from "solid-js";
import type { Issue } from "~/api/types";
import { cardData, isCard } from "./dnd";

type Options = {
  el: () => HTMLElement | undefined;
  issue: () => Issue;
  scope: string;
  /** Off for read-only sessions and rows still being created. */
  enabled: () => boolean;
  /** Ids of the cards just above and below, to hide an edge that would not move anything. */
  prevId?: () => string | undefined;
  nextId?: () => string | undefined;
};

/**
 * A card or row you can drag, and drop other cards on (top or bottom half: before or after it).
 * `dragging` dims the source; `edge` is where the drop line shows. Registered while mounted and enabled.
 */
export function useDragItem(o: Options) {
  const [dragging, setDragging] = createSignal(false);
  const [edge, setEdge] = createSignal<Edge | null>(null);
  // Only the id is tracked: a cache update replaces the issue object, which must not re-register mid-drag.
  const id = createMemo(() => o.issue().id);
  const shown = (e: Edge | null, source: string): Edge | null => {
    if (source === id()) return null;
    if (e === "top" && o.prevId?.() === source) return null;
    if (e === "bottom" && o.nextId?.() === source) return null;
    return e;
  };
  createEffect(() => {
    const element = o.el();
    if (!element || !o.enabled()) return;
    id();
    const stop = combine(
      draggable({
        element,
        getInitialData: () => cardData(o.scope, untrack(o.issue)),
        onDragStart: () => setDragging(true),
        onDrop: () => setDragging(false),
      }),
      dropTargetForElements({
        element,
        canDrop: ({ source }) => isCard(source.data, o.scope),
        getData: ({ input }) =>
          attachClosestEdge(cardData(o.scope, untrack(o.issue)), {
            element,
            input,
            allowedEdges: ["top", "bottom"],
          }),
        // Stays the target in the gap between cards, so the line does not jump to the column's end.
        getIsSticky: () => true,
        onDragEnter: ({ self, source }) =>
          setEdge(shown(extractClosestEdge(self.data), source.data.id as string)),
        onDrag: ({ self, source }) => setEdge(shown(extractClosestEdge(self.data), source.data.id as string)),
        onDragLeave: () => setEdge(null),
        onDrop: () => setEdge(null),
      }),
    );
    onCleanup(() => {
      stop();
      setDragging(false);
      setEdge(null);
    });
  });
  return { dragging, edge };
}
