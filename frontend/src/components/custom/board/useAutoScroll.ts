import { autoScrollForElements } from "@atlaskit/pragmatic-drag-and-drop-auto-scroll/element";
import { createEffect, onCleanup } from "solid-js";
import { isCard } from "./dnd";

/**
 * Scrolls `el` while one of this board's cards is dragged near its edge (R85): the board sideways (seven
 * columns are wider than most laptops, so Done and Canceled start off-screen) and each column up and down.
 */
export function useAutoScroll(el: () => HTMLElement | undefined, scope: string) {
  createEffect(() => {
    const element = el();
    if (!element) return;
    onCleanup(autoScrollForElements({ element, canScroll: ({ source }) => isCard(source.data, scope) }));
  });
}
