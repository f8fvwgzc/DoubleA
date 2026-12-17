/*
 * Pagination – ported from affectUI "Pagination" (clean style).
 * Source: https://www.affectui.com/components/pagination
 *         https://github.com/flohoeller/affectui/blob/main/components/pagination-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import {
  createEffect,
  createSignal,
  For,
  on,
  onCleanup,
  onMount,
  Show,
  splitProps,
  type JSX,
} from "solid-js";
import { cn } from "~/lib/utils";
import { fmt, PageGap, PageNumber, PageRange, pageSlots, PageStep, RowsPerPage } from "./PaginationParts";

export { pageSlots } from "./PaginationParts";

export type PaginationProps = Omit<JSX.HTMLAttributes<HTMLElement>, "children" | "onChange"> & {
  /** The page shown, from 1 */
  page: number;
  onPageChange: (page: number) => void;
  /** All rows – shows the range ("1–20 of 1,284") and works out the pages */
  total?: number;
  /** Rows on a page */
  pageSize?: number;
  /** The number of pages, when you don't know the total rows */
  pageCount?: number;
  /** Shows a rows-per-page choice with these sizes, e.g. [10, 20, 50] */
  pageSizes?: number[];
  /** A new size; the page that holds the first row you saw is passed to onPageChange as well */
  onPageSizeChange?: (pageSize: number) => void;
  /** Page numbers on each side of the current one */
  siblings?: number;
  /** Only the range and the arrows – no page numbers, e.g. under a small table */
  compact?: boolean;
  /** While rows load: shown, but nothing can be pressed */
  disabled?: boolean;
};

/**
 * Moves through pages of rows: the range you see, previous and next, page numbers with … between them and, when
 * given sizes, a rows-per-page choice. The numbers keep a fixed count of slots and one width, so nothing jumps.
 * When the row gets too narrow for the numbers, only the range and the arrows stay.
 */
export function Pagination(props: PaginationProps) {
  const [l, rest] = splitProps(props, [
    "page",
    "onPageChange",
    "total",
    "pageSize",
    "pageCount",
    "pageSizes",
    "onPageSizeChange",
    "siblings",
    "compact",
    "disabled",
    "class",
    "style",
    "aria-label",
  ]);
  const size = () => Math.max(1, Math.floor(l.pageSize ?? 20) || 1);
  const rows = () => (l.total != null && Number.isFinite(l.total) ? Math.max(0, Math.floor(l.total)) : null);
  const count = () => {
    const r = rows();
    return Math.max(1, r != null ? Math.ceil(r / size()) : Math.floor(l.pageCount ?? 1) || 1);
  };
  const page = () => Math.min(count(), Math.max(1, Math.floor(l.page) || 1));
  const sib = () => Math.max(0, Math.floor(l.siblings ?? 1) || 0);
  const slots = () => pageSlots(page(), count(), sib());
  const sizes = () =>
    l.pageSizes?.length
      ? [...new Set([...l.pageSizes, size()])].filter((s) => s > 0).toSorted((a, b) => a - b)
      : null;

  // Too narrow for the numbers: only the range and the arrows (checked after each render, again when wider)
  let nav!: HTMLElement;
  const setNav = (el: HTMLElement) => (nav = el);
  let tightAt = 0;
  const [tight, setTight] = createSignal(false);
  createEffect(on([count, sib, () => l.compact], () => setTight(false), { defer: true }));
  createEffect(() => {
    if (tight() || l.compact) return;
    slots();
    if (nav.scrollWidth > nav.clientWidth + 1) {
      tightAt = nav.clientWidth;
      setTight(true);
    }
  });
  onMount(() => {
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (nav.clientWidth > tightAt + 1) setTight(false);
    });
    ro.observe(nav);
    onCleanup(() => ro.disconnect());
  });

  // After a number is pressed, the focus follows the page to its new slot
  let follow = false;
  createEffect(
    on(page, (p) => {
      if (follow) nav.querySelector<HTMLElement>(`[data-page="${p}"]`)?.focus({ preventScroll: true });
      follow = false;
    }),
  );
  const go = (to: number, fromNumber = false) => {
    if (l.disabled) return;
    const next = Math.min(count(), Math.max(1, to));
    if (next === page()) return;
    follow = fromNumber && nav.contains(document.activeElement);
    l.onPageChange(next);
  };
  const changeSize = (next: number) => {
    const keep = Math.floor(((page() - 1) * size()) / next) + 1;
    l.onPageSizeChange?.(next);
    // Keep the first row you saw on screen
    if (keep !== page()) l.onPageChange(keep);
  };

  return (
    <nav
      {...rest}
      ref={setNav}
      aria-label={l["aria-label"] ?? "Pagination"}
      data-disabled={l.disabled || undefined}
      style={{
        ...(typeof l.style === "object" ? l.style : {}),
        "--pg-digits": String(fmt.format(count()).length),
      }}
      class={cn(
        "flex min-w-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 text-[13px] leading-5 whitespace-nowrap tabular-nums",
        "text-black/45 antialiased dark:text-white/45 pointer-coarse:text-[15px]",
        l.class,
      )}
    >
      <div class="flex min-w-0 items-center gap-4">
        <Show when={sizes()}>
          {(list) => <RowsPerPage sizes={list()} size={size()} disabled={l.disabled} onChange={changeSize} />}
        </Show>
        <PageRange
          rows={rows()}
          first={rows() === 0 ? 0 : (page() - 1) * size() + 1}
          last={Math.min(page() * size(), rows() ?? 0)}
          page={page()}
          count={count()}
        />
      </div>

      <ul class={cn("m-0 ms-auto flex list-none items-center gap-0.5 p-0", l.disabled && "opacity-50")}>
        <PageStep dir="prev" off={!!l.disabled || page() <= 1} onClick={() => go(page() - 1)} />
        <Show when={!l.compact && !tight()}>
          <For each={slots()}>
            {(p) => (
              <Show when={p !== 0} fallback={<PageGap />}>
                <PageNumber
                  page={p}
                  current={p === page()}
                  disabled={l.disabled}
                  onClick={() => go(p, true)}
                />
              </Show>
            )}
          </For>
        </Show>
        <PageStep dir="next" off={!!l.disabled || page() >= count()} onClick={() => go(page() + 1)} />
      </ul>
    </nav>
  );
}
