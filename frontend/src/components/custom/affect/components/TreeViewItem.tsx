/*
 * TreeView rows – ported from affectUI "Tree View" (clean style).
 * Source: https://www.affectui.com/components/tree-view
 *         https://github.com/flohoeller/affectui/blob/main/components/tree-view-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { ChevronRight } from "lucide-solid";
import { createEffect, createSignal, For, Show } from "solid-js";
import { cn } from "~/lib/utils";

import { indent, type Entry, type TreeCtx } from "./TreeViewModel";

/** One row and, for a branch, its children – which grow and shrink in height */
export function TreeItem(props: { entry: Entry; ctx: TreeCtx }) {
  const e = props.entry;
  const ctx = props.ctx;
  const branch = e.kids !== null;
  const disabled = !!e.node.disabled;
  const open = () => branch && ctx.isOpen(e.id);
  const isSelected = () => e.id === ctx.selected();
  // Branches that were open once keep their rows, so closing (and opening again) can animate
  const [mounted, setMounted] = createSignal(false);
  createEffect(() => open() && setMounted(true));
  const icon = () => (open() && e.node.openIcon != null ? e.node.openIcon : e.node.icon);
  const labelId = `${ctx.uid}-l${e.n}`;
  const metaId = `${ctx.uid}-m${e.n}`;

  return (
    <li
      role="treeitem"
      data-id={e.id}
      aria-level={e.depth + 1}
      aria-posinset={e.pos}
      aria-setsize={e.size}
      aria-expanded={branch ? open() : undefined}
      aria-selected={isSelected()}
      aria-disabled={disabled || undefined}
      aria-labelledby={labelId}
      aria-describedby={e.node.meta != null ? metaId : undefined}
      tabIndex={e.id === ctx.stop() ? 0 : -1}
      onFocus={(ev) => ev.target === ev.currentTarget && ctx.setFocused(e.id)}
      // The ring sits on the row, inside it – never around the open branch below
      class="m-0 block p-0 outline-none [&:focus-visible>[data-row]]:outline-2 [&:focus-visible>[data-row]]:-outline-offset-2 [&:focus-visible>[data-row]]:outline-[#0060e2b3]"
    >
      {/* The li is the treeitem (and takes the focus); the row is its visual – the tree's keydown handles keys */}
      <div
        role="presentation"
        data-row=""
        data-selected={isSelected() || undefined}
        data-open={open() || undefined}
        data-disabled={disabled || undefined}
        style={{ "padding-inline-start": indent(e.depth), "padding-inline-end": "6px" }}
        // A disabled row takes no focus from a press – the focus stays where it was
        onMouseDown={(ev) => disabled && ev.preventDefault()}
        onClick={() => {
          if (disabled) return;
          ctx.select(e);
          if (branch) ctx.setOpen(e.id, !open());
        }}
        class={cn(
          "group/row flex h-7 cursor-pointer items-center gap-1 overflow-hidden rounded-md select-none pointer-coarse:h-9",
          "transition-colors duration-[90ms] [-webkit-tap-highlight-color:transparent] motion-reduce:transition-none",
          "data-[selected]:bg-black/6 dark:data-[selected]:bg-white/8",
          "hover:not-data-selected:not-data-disabled:bg-black/3 dark:hover:not-data-selected:not-data-disabled:bg-white/4",
          "data-[disabled]:cursor-not-allowed data-[disabled]:opacity-40",
        )}
      >
        <span
          aria-hidden="true"
          onClick={(ev) => {
            // The chevron only opens and closes – it doesn't select
            if (!branch) return;
            ev.stopPropagation();
            if (!disabled) ctx.setOpen(e.id, !open());
          }}
          class={cn(
            "grid size-4 shrink-0 place-items-center text-black/27 dark:text-white/28",
            "transition-[rotate,color] duration-200 ease-[cubic-bezier(0.25,0.9,0.3,1)] motion-reduce:transition-none",
            "group-hover/row:text-black/45 group-data-[open]/row:rotate-90 rtl:group-data-[open]/row:-rotate-90 dark:group-hover/row:text-white/45",
          )}
        >
          <Show when={branch}>
            <ChevronRight class="size-3 stroke-2 rtl:-scale-x-100" />
          </Show>
        </span>
        <Show when={icon()}>
          <span
            aria-hidden="true"
            class="me-1 grid size-4 shrink-0 place-items-center overflow-hidden text-black/45 group-data-[selected]/row:text-black/88 dark:text-white/46 dark:group-data-[selected]/row:text-white/90 [&_svg]:size-full"
          >
            {icon()}
          </span>
        </Show>
        <span id={labelId} dir="auto" title={e.node.label} class="min-w-0 flex-auto truncate">
          {e.node.label}
        </span>
        <Show when={e.node.meta != null}>
          <span
            id={metaId}
            dir="auto"
            class="ms-2 max-w-[45%] shrink-0 truncate text-xs leading-4 text-black/45 tabular-nums dark:text-white/45"
          >
            {e.node.meta}
          </span>
        </Show>
      </div>
      <Show when={e.kids}>
        {(kids) => (
          // Closed, its rows are hidden from the keyboard and screen readers too
          <div
            data-open={open() || undefined}
            class="invisible grid grid-rows-[0fr] transition-[grid-template-rows,visibility] duration-[220ms] ease-[cubic-bezier(0.25,0.9,0.3,1)] data-[open]:visible data-[open]:grid-rows-[1fr] motion-reduce:transition-none"
          >
            <ul
              // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role -- WAI-ARIA tree: a branch's children are a group
              role="group"
              style={{ "--tv-guide": indent(e.depth, 7.5) }}
              class={cn(
                "relative m-0 min-h-0 list-none overflow-hidden p-0",
                // Guides: a thin line under each open branch's chevron – darker where the selected row is
                ctx.guides() && [
                  "before:pointer-events-none before:absolute before:inset-y-0.5 before:start-(--tv-guide) before:w-px before:transition-colors",
                  "before:bg-black/7 has-[>li>[data-selected]]:before:bg-black/20 dark:before:bg-white/8 dark:has-[>li>[data-selected]]:before:bg-white/24",
                ],
              )}
            >
              <Show when={mounted()}>
                <Show
                  when={kids().length}
                  fallback={
                    <li
                      role="none"
                      style={{ "padding-inline-start": indent(e.depth + 1, 20) }}
                      class="flex h-7 items-center text-xs whitespace-nowrap text-black/27 dark:text-white/28"
                    >
                      {ctx.emptyText()}
                    </li>
                  }
                >
                  <For each={kids()}>{(k) => <TreeItem entry={k} ctx={ctx} />}</For>
                </Show>
              </Show>
            </ul>
          </div>
        )}
      </Show>
    </li>
  );
}
