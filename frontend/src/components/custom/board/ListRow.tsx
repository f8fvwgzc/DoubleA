import { createSignal, Show } from "solid-js";
import { isTemp } from "~/api/cache";
import type { Issue } from "~/api/types";
import { cn } from "~/lib/utils";
import { IssueRow } from "../issue/IssueRow";
import { DropIndicator } from "./DropIndicator";
import { followMove, useFollowFocus } from "./followFocus";
import { useDragItem } from "./useDragItem";

/** The row's title link would start its own drag (of its URL): switch that off where a row drag starts. */
const noLinkDrag = (e: PointerEvent) => {
  if (e.target instanceof Element) e.target.closest("a")?.setAttribute("draggable", "false");
};

/**
 * An IssueRow you can drag to another place or status group, with the same helpers as the board. A status
 * picked from its menu moves it to another group; focus follows it there.
 */
export function ListRow(props: {
  issue: Issue;
  scope: string;
  canDrag: boolean;
  prevId?: string;
  nextId?: string;
}) {
  const [el, setEl] = createSignal<HTMLLIElement>();
  const dnd = useDragItem({
    el,
    issue: () => props.issue,
    scope: props.scope,
    enabled: () => props.canDrag && !isTemp(props.issue.id),
    prevId: () => props.prevId,
    nextId: () => props.nextId,
  });
  useFollowFocus(
    () => props.issue.id,
    () => el()?.querySelector<HTMLElement>("a[href]"),
  );
  return (
    <li
      ref={setEl}
      on:pointerdown={{ handleEvent: noLinkDrag, capture: true }}
      class={cn("relative", dnd.dragging() && "opacity-40")}
    >
      <IssueRow issue={props.issue} onStatusPick={() => followMove(props.issue.id)} />
      <Show when={dnd.edge()}>{(e) => <DropIndicator edge={e()} />}</Show>
    </li>
  );
}
