/*
 * TreeView – ported from affectUI "Tree View" (clean style).
 * Source: https://www.affectui.com/components/tree-view
 *         https://github.com/flohoeller/affectui/blob/main/components/tree-view-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createMemo, createSignal, createUniqueId, For, on } from "solid-js";
import { cn } from "~/lib/utils";
import { TreeItem } from "./TreeViewItem";
import {
  createTypeAhead,
  normalize,
  visibleRows,
  type Entry,
  type TreeCtx,
  type TreeNode,
} from "./TreeViewModel";

export type { TreeNode } from "./TreeViewModel";

export type TreeViewProps = {
  items: TreeNode[];
  /** Controlled: the ids of the open branches */
  expanded?: string[];
  /** Uncontrolled: the branches open at the start */
  defaultExpanded?: string[];
  onExpandedChange?: (expanded: string[]) => void;
  /** Controlled: the id of the selected row, or null for none */
  selected?: string | null;
  /** Uncontrolled: the row selected at the start */
  defaultSelected?: string | null;
  /** A row was picked – by a click, Enter or Space */
  onSelect?: (id: string, node: TreeNode) => void;
  /** Thin vertical lines that show each level – on by default */
  guides?: boolean;
  /** Shown inside an open branch without children */
  emptyText?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  class?: string;
};

/**
 * A nested list of projects, folders or any hierarchy. Follows the WAI-ARIA tree pattern: one tab stop, ↑ ↓ move,
 * → opens or goes to the first child, ← closes or goes to the parent, Home / End, * opens every sibling, and typing
 * a name jumps to it. Quiet 28px rows, gray glyphs, a light-gray fill for the selected row.
 */
export function TreeView(props: TreeViewProps) {
  const uid = createUniqueId();
  let root!: HTMLUListElement;
  const setRoot = (el: HTMLUListElement) => (root = el);
  const model = createMemo(() => normalize(props.items));

  const [innerOpen, setInnerOpen] = createSignal<string[]>(
    Array.isArray(props.defaultExpanded) ? props.defaultExpanded : [],
  );
  const openList = () =>
    props.expanded !== undefined ? (Array.isArray(props.expanded) ? props.expanded : []) : innerOpen();
  const open = createMemo(() => new Set(openList().map(String)));
  const [innerSel, setInnerSel] = createSignal<string | null>(props.defaultSelected ?? null);
  const selected = () => (props.selected !== undefined ? props.selected : innerSel());
  const [focused, setFocused] = createSignal<string | null>(null);

  // The rows you can see, top to bottom, and those the keyboard can reach
  const visible = createMemo(() => visibleRows(model().roots, open()));
  const nav = () => visible().filter((e) => !e.node.disabled);

  const openMany = (ids: string[], to: boolean) => {
    const change = ids.filter((id) => open().has(id) !== to);
    if (!change.length) return;
    const next = to ? [...openList(), ...change] : openList().filter((x) => !change.includes(String(x)));
    if (props.expanded === undefined) setInnerOpen(next);
    props.onExpandedChange?.(next);
  };
  const select = (e: Entry) => {
    if (e.node.disabled) return;
    if (props.selected === undefined) setInnerSel(e.id);
    props.onSelect?.(e.id, e.node);
  };
  const focusId = (id: string | null | undefined) => {
    if (id) root.querySelector<HTMLElement>(`[role="treeitem"][data-id="${CSS.escape(id)}"]`)?.focus();
  };

  // One tab stop: the row last focused, else the selected one, else the first
  const stop = () => {
    const list = nav();
    return (list.find((e) => e.id === focused()) ?? list.find((e) => e.id === selected()) ?? list[0])?.id;
  };

  // A branch closed around the focused row (e.g. from outside): the focus moves up to the nearest row still shown
  createEffect(
    on(visible, (rows) => {
      const active = document.activeElement as HTMLElement | null;
      if (!active || !root.contains(active) || active.getAttribute("role") !== "treeitem") return;
      const shown = new Set(rows.map((e) => e.id));
      let id: string | null | undefined = active.dataset.id;
      if (id && shown.has(id)) return;
      while (id && !shown.has(id)) id = model().byId.get(id)?.parent;
      focusId(id);
    }),
  );

  const typeAhead = createTypeAhead();

  const onKeyDown = (ev: KeyboardEvent) => {
    const el = ev.target as HTMLElement;
    if (el.getAttribute("role") !== "treeitem" || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const e = model().byId.get(el.dataset.id ?? "");
    if (!e) return;
    const list = nav();
    const at = list.indexOf(e);
    // In right-to-left pages → closes and ← opens
    const rtl = getComputedStyle(root).direction === "rtl";
    const isOpen = e.kids !== null && open().has(e.id);
    const canOpen = e.kids !== null && !e.node.disabled;
    let done = true;
    switch (ev.key) {
      case "ArrowDown":
        focusId(list[at + 1]?.id);
        break;
      case "ArrowUp":
        focusId(at > 0 ? list[at - 1].id : undefined);
        break;
      case "Home":
        focusId(list[0]?.id);
        break;
      case "End":
        focusId(list[list.length - 1]?.id);
        break;
      case rtl ? "ArrowLeft" : "ArrowRight":
        if (canOpen && !isOpen) openMany([e.id], true);
        else if (canOpen) focusId(e.kids!.find((k) => !k.node.disabled)?.id);
        break;
      case rtl ? "ArrowRight" : "ArrowLeft":
        if (isOpen) openMany([e.id], false);
        else focusId(e.parent);
        break;
      case "Enter":
        select(e);
        if (canOpen) openMany([e.id], !isOpen);
        break;
      case " ":
        select(e);
        break;
      case "*": {
        const siblings = e.parent ? (model().byId.get(e.parent)?.kids ?? []) : model().roots;
        openMany(
          siblings.filter((s) => s.kids && !s.node.disabled).map((s) => s.id),
          true,
        );
        break;
      }
      default:
        if (ev.key.length === 1 && /\S/.test(ev.key)) focusId(typeAhead(ev.key, list, at));
        else done = false;
    }
    if (done) ev.preventDefault();
  };

  const ctx: TreeCtx = {
    uid,
    guides: () => props.guides !== false,
    emptyText: () => props.emptyText ?? "Empty",
    isOpen: (id) => open().has(id),
    selected,
    stop,
    setFocused,
    setOpen: (id, to) => openMany([id], to),
    select,
  };

  return (
    <ul
      ref={setRoot}
      role="tree"
      aria-label={props["aria-label"]}
      aria-labelledby={props["aria-labelledby"]}
      onKeyDown={onKeyDown}
      class={cn(
        "m-0 block min-w-0 list-none p-0 text-[13px] leading-5 text-black/88 antialiased dark:text-white/90",
        props.class,
      )}
    >
      <For each={model().roots}>{(e) => <TreeItem entry={e} ctx={ctx} />}</For>
    </ul>
  );
}
