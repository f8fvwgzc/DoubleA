import { monitorForElements } from "@atlaskit/pragmatic-drag-and-drop/adapter/element-adapter";
import { onCleanup, onMount } from "solid-js";
import type { Issue, Status } from "~/api/types";
import { BOARD_STATUSES } from "./columns";
import { dropAt, isCard } from "./dnd";
import { planDrop } from "./place";
import { useMoveIssue } from "./useMoveIssue";

/**
 * Watches the drags of one board or list (`scope`) and, on drop, moves the card to the innermost target:
 * a card's edge (before or after it) or a column's end. Tied neighbours get new orders too (see planDrop).
 */
export function useDropMonitor(scope: string, groups: () => Record<Status, Issue[]>) {
  const move = useMoveIssue();
  onMount(() => {
    const stop = monitorForElements({
      canMonitor: ({ source }) => isCard(source.data, scope),
      onDrop: ({ source, location }) => {
        const target = location.current.dropTargets[0];
        const at = target && dropAt(target.data, scope);
        if (!at) return;
        const g = groups();
        // Looked up now, not from the drag data: the issue may have changed while it was dragged.
        const issue = BOARD_STATUSES.flatMap((s) => g[s]).find((x) => x.id === source.data.id);
        if (!issue) return;
        for (const m of planDrop(g, issue, at)) move(m.issue, m.to);
      },
    });
    onCleanup(stop);
  });
}
