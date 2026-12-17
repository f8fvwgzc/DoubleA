import {
  dropTargetForElements,
  type ElementDropTargetEventBasePayload,
} from "@atlaskit/pragmatic-drag-and-drop/adapter/element-adapter";
import { createEffect, createSignal, onCleanup } from "solid-js";
import type { Status } from "~/api/types";
import { groupData, isCard } from "./dnd";

/**
 * A column (board) or group (list) as a drop target: a drop on its empty space puts the card at its end.
 * `over`: a card is dragged anywhere over it; `atEnd`: over its empty space (no card under the pointer);
 * `source`: the id of the card being dragged, while it is over.
 */
export function useDropGroup(o: { el: () => HTMLElement | undefined; status: () => Status; scope: string }) {
  const [over, setOver] = createSignal(false);
  const [atEnd, setAtEnd] = createSignal(false);
  const [source, setSource] = createSignal<string | null>(null);
  const reset = () => {
    setOver(false);
    setAtEnd(false);
    setSource(null);
  };
  const track = (a: ElementDropTargetEventBasePayload) => {
    setOver(true);
    setAtEnd(a.location.current.dropTargets[0]?.element === a.self.element);
    setSource(a.source.data.id as string);
  };
  createEffect(() => {
    const element = o.el();
    if (!element) return;
    const stop = dropTargetForElements({
      element,
      canDrop: (a) => isCard(a.source.data, o.scope),
      getData: () => groupData(o.scope, o.status()),
      onDragEnter: track,
      onDrag: track,
      onDragLeave: reset,
      onDrop: reset,
    });
    onCleanup(() => {
      stop();
      reset();
    });
  });
  return { over, atEnd, source };
}
