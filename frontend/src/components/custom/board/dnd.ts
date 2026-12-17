import { extractClosestEdge } from "@atlaskit/pragmatic-drag-and-drop-hitbox/closest-edge/extract-closest-edge";
import type { Issue, Status } from "~/api/types";
import type { DropAt } from "./place";

/**
 * Drag data shared by the board and the list. `scope` is one board or list on screen: its cards only
 * drop on its own columns (another drag-and-drop list, like the chat pins, never sees them).
 */
const CARD = "doublea-board-card";
const GROUP = "doublea-board-group";

type Data = Record<string | symbol, unknown>;
export type CardData = { kind: typeof CARD; scope: string; id: string; status: Status };

export const cardData = (scope: string, issue: Issue): CardData => ({
  kind: CARD,
  scope,
  id: issue.id,
  status: issue.status,
});
export const groupData = (scope: string, status: Status) => ({ kind: GROUP, scope, status });

export const isCard = (d: Data, scope: string): d is Data & CardData => d.kind === CARD && d.scope === scope;

/** The drop place a target's data stands for (a card's edge, or a column's end); null for anything else. */
export function dropAt(d: Data, scope: string): DropAt | null {
  if (d.scope !== scope) return null;
  if (d.kind === GROUP) return { status: d.status as Status };
  if (d.kind === CARD) return { status: d.status as Status, id: d.id as string, edge: extractClosestEdge(d) };
  return null;
}
