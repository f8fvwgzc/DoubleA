/*
 * TreeView model – ported from affectUI "Tree View" (clean style).
 * Source: https://www.affectui.com/components/tree-view
 *         https://github.com/flohoeller/affectui/blob/main/components/tree-view-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import type { JSX } from "solid-js";

export type TreeNode = {
  /** Unique in the whole tree */
  id: string;
  /** The name – one line, long ones end in … with the full name on hover; also what typing jumps to */
  label: string;
  /** A glyph before the name, e.g. a folder or file icon (16px) */
  icon?: JSX.Element;
  /** A glyph for while the branch is open, e.g. an open folder – falls back to icon */
  openIcon?: JSX.Element;
  /** Quiet text at the end of the row, e.g. a count or a key */
  meta?: JSX.Element;
  disabled?: boolean;
  /** Its children – any list (even an empty one) makes it a branch that opens and closes */
  children?: TreeNode[];
};

/** A node with what the tree works out about it once: its level, parent, place among its siblings */
export type Entry = {
  node: TreeNode;
  id: string;
  n: number;
  depth: number;
  parent: string | null;
  pos: number;
  size: number;
  kids: Entry[] | null;
};

/** Gaps and repeated ids drop out – one id, one row (and no endless loop if a node holds itself) */
export function normalize(items: TreeNode[]) {
  const byId = new Map<string, Entry>();
  let n = 0;
  const walk = (list: unknown, depth: number, parent: string | null): Entry[] => {
    const out: Entry[] = [];
    for (const node of Array.isArray(list) ? (list as TreeNode[]) : []) {
      if (!node || node.id == null || byId.has(String(node.id))) continue;
      const e: Entry = { node, id: String(node.id), n: n++, depth, parent, pos: 0, size: 0, kids: null };
      byId.set(e.id, e);
      out.push(e);
    }
    out.forEach((e, i) => {
      e.pos = i + 1;
      e.size = out.length;
      e.kids = Array.isArray(e.node.children) ? walk(e.node.children, depth + 1, e.id) : null;
    });
    return out;
  };
  return { roots: walk(items, 0, null), byId };
}

/** What every row needs from the tree */
export type TreeCtx = {
  uid: string;
  guides: () => boolean;
  emptyText: () => string;
  isOpen: (id: string) => boolean;
  selected: () => string | null | undefined;
  /** The one row in the tab order */
  stop: () => string | undefined;
  setFocused: (id: string) => void;
  setOpen: (id: string, to: boolean) => void;
  select: (e: Entry) => void;
};

/** Each level indents 16px, at most to 45% of the width */
export const indent = (depth: number, extra = 0) => `calc(6px + min(${depth * 16}px, 45%) + ${extra}px)`;

/** The rows you can see, top to bottom: every root and the children of each open branch */
export function visibleRows(roots: Entry[], open: Set<string>) {
  const out: Entry[] = [];
  const walk = (list: Entry[]) => {
    for (const e of list) {
      out.push(e);
      if (e.kids && open.has(e.id)) walk(e.kids);
    }
  };
  walk(roots);
  return out;
}

/** Typing a name jumps to the next row that starts with it; the same letter again steps through them */
export function createTypeAhead() {
  const typed = { text: "", at: 0 };
  return (key: string, rows: Entry[], from: number): string | undefined => {
    const now = Date.now();
    typed.text = now - typed.at > 700 ? key : typed.text + key;
    typed.at = now;
    const q = typed.text.toLocaleLowerCase();
    const same = [...q].every((c) => c === q[0]);
    const needle = same ? q[0] : q;
    for (let k = 0; k < rows.length; k++) {
      const e = rows[((same ? from + 1 : from) + k + rows.length) % rows.length];
      if (
        String(e.node.label ?? "")
          .trimStart()
          .toLocaleLowerCase()
          .startsWith(needle)
      )
        return e.id;
    }
  };
}
