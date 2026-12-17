import type { Edge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/types";
import type { Issue, Status } from "~/api/types";
import { between } from "./columns";

/** Where a dragged issue lands: on a card's top or bottom edge, or a column's empty space (its end). */
export type DropAt = { status: Status; id?: string; edge?: Edge | null };
export type Move = { issue: Issue; to: { status: Status; sortOrder: number } };

/** A neighbour that gets a new order to make room: `list[at]` moves to `order`. */
export type Shift = { at: number; order: number };

/** `count` orders evenly spaced strictly between `lo` and `hi`, low to high. */
const spread = (lo: number, hi: number, count: number) =>
  Array.from({ length: count }, (_, k) => lo + ((hi - lo) * (k + 1)) / (count + 1));

/**
 * Orders that put a card at `index` of `list` (its target column without it, sorted).
 * Neighbours with the same order (work-svc creates issues with 0) cannot be split by a midpoint. Then the
 * smaller side of that tie makes room, so a drop sends as few PATCHes as it can: the tied cards before
 * `index` move down towards the order before the tie, or the tied cards from `index` on move up towards
 * the order after it. Every PATCH bumps that issue's `updated_at` on the server, hence "as few".
 */
export function placeAt(list: Issue[], index: number): { sortOrder: number; shift: Shift[] } {
  const prev = list[index - 1]?.sort_order;
  const next = list[index]?.sort_order;
  if (prev === undefined || next === undefined || prev < next)
    return { sortOrder: between(prev, next), shift: [] };
  const tie = prev; // sorted, so prev === next
  let start = index - 1;
  while (start > 0 && list[start - 1].sort_order >= tie) start--;
  let end = index;
  while (end < list.length && list[end].sort_order <= tie) end++;
  const before = index - start;
  const after = end - index;
  if (after <= before) {
    const ceiling = list[end]?.sort_order ?? tie + after + 1;
    const orders = spread(tie, ceiling, after + 1); // the card first, then the cards after it
    return { sortOrder: orders[0], shift: orders.slice(1).map((order, k) => ({ at: index + k, order })) };
  }
  const floor = list[start - 1]?.sort_order ?? tie - before - 1;
  const orders = spread(floor, tie, before + 1); // the cards before it, then the card last
  return {
    sortOrder: orders[before],
    shift: orders.slice(0, before).map((order, k) => ({ at: start + k, order })),
  };
}

/**
 * The PATCHes a drop needs: the dragged issue first, then any tied neighbours that make room.
 * Empty when the drop changes nothing (same column, same place, or onto itself).
 */
export function planDrop(groups: Record<Status, Issue[]>, issue: Issue, at: DropAt): Move[] {
  const full = groups[at.status];
  if (!full || at.id === issue.id) return [];
  const list = full.filter((x) => x.id !== issue.id);
  let index = list.length;
  if (at.id) {
    const hit = list.findIndex((x) => x.id === at.id);
    if (hit >= 0) index = at.edge === "bottom" ? hit + 1 : hit;
  }
  if (issue.status === at.status && full.findIndex((x) => x.id === issue.id) === index) return [];
  const { sortOrder, shift } = placeAt(list, index);
  return [
    { issue, to: { status: at.status, sortOrder } },
    ...shift.map((s) => ({ issue: list[s.at], to: { status: at.status, sortOrder: s.order } })),
  ];
}
