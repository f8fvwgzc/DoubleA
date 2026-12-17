/*
 * Breadcrumb – ported from affectUI "Breadcrumb" (clean style).
 * Source: https://www.affectui.com/components/breadcrumb
 *         https://github.com/flohoeller/affectui/blob/main/components/breadcrumb-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { ChevronRight } from "lucide-solid";
import {
  batch,
  createEffect,
  createMemo,
  createSignal,
  For,
  on,
  onCleanup,
  Show,
  splitProps,
  type JSX,
} from "solid-js";
import { cn } from "~/lib/utils";
import { BreadcrumbMore, Crumb, type BreadcrumbItem } from "./BreadcrumbMenu";

export type { BreadcrumbItem } from "./BreadcrumbMenu";

export type BreadcrumbProps = Omit<JSX.HTMLAttributes<HTMLElement>, "children"> & {
  /** From the top down; the last one is the page you are on */
  items: BreadcrumbItem[];
  /** What sits between the crumbs */
  separator?: "slash" | "chevron" | JSX.Element;
  /** The most crumbs shown before the middle folds into … (the first and the last ones stay) */
  maxItems?: number;
};

/** A label may take at most 200px before it shortens */
const CAP = 200;

/** The width the crumbs want: each at its full name, but no more than the 200px a label may take */
function need(ol: HTMLElement) {
  let sum = 0;
  for (const li of Array.from(ol.children) as HTMLElement[]) {
    const label = li.querySelector<HTMLElement>("[data-label]");
    const box = li.getBoundingClientRect().width;
    sum += label ? box - label.getBoundingClientRect().width + Math.min(label.scrollWidth, CAP) : box;
  }
  return sum;
}

/**
 * The trail from the top of a hierarchy to the page you are on. A long trail folds its middle into a … menu –
 * past maxItems, and on its own when the row gets too narrow. Long names shorten with … and show in full on hover.
 */
export function Breadcrumb(props: BreadcrumbProps) {
  const [l, rest] = splitProps(props, ["items", "separator", "maxItems", "class", "aria-label"]);
  const [list, setList] = createSignal<HTMLOListElement>();
  const items = createMemo(() => (Array.isArray(l.items) ? l.items : []));
  const n = () => items().length;
  // Folded by count: everything past maxItems, taken from just after the first crumb
  const byCount = () => {
    const max = Math.max(2, l.maxItems ?? 4);
    return n() > max ? n() - max : 0;
  };
  // Folded by width: one more each time the row doesn't fit, until only the first and the current are left
  const [extra, setExtra] = createSignal(0);
  const [width, setWidth] = createSignal(0);
  const hidden = () => Math.min(Math.max(0, n() - 2), byCount() + extra());
  const folded = () => items().slice(1, 1 + hidden());
  const tail = () => items().slice(1 + hidden());

  // New crumbs start over from the folding by count
  createEffect(on(items, () => setExtra(0), { defer: true }));
  // After each render: still too tight for every crumb at a readable width – fold one more
  createEffect(() => {
    const ol = list();
    width();
    if (!ol || hidden() >= n() - 2) return;
    if (need(ol) > ol.clientWidth + 1) setExtra((e) => e + 1);
  });
  // A narrower or wider row starts over from the folding by count
  createEffect(() => {
    const ol = list();
    if (!ol || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (Math.abs(ol.clientWidth - width()) < 1) return;
      batch(() => {
        setExtra(0);
        setWidth(ol.clientWidth);
      });
    });
    ro.observe(ol);
    onCleanup(() => ro.disconnect());
  });

  const Sep = () => (
    <li
      role="presentation"
      aria-hidden="true"
      class="grid min-w-5 shrink-0 place-items-center px-0.5 text-black/27 select-none dark:text-white/28"
    >
      {l.separator == null || l.separator === "slash" ? (
        "/"
      ) : l.separator === "chevron" ? (
        <ChevronRight class="size-3 rtl:-scale-x-100" stroke-width={1.5} />
      ) : (
        l.separator
      )}
    </li>
  );

  return (
    <Show when={n() > 0}>
      <nav
        {...rest}
        aria-label={l["aria-label"] ?? "Breadcrumb"}
        class={cn(
          "block min-w-0 text-[13px] leading-5 text-black/45 antialiased dark:text-white/45",
          l.class,
        )}
      >
        <ol ref={setList} class="m-0 flex min-w-0 list-none items-center p-0 whitespace-nowrap">
          <li class={cn("flex min-w-0 items-center", n() === 1 ? "shrink" : "shrink-0")}>
            <Crumb item={items()[0]} current={n() === 1} />
          </li>
          <Show when={hidden() > 0}>
            <Sep />
            <li class="flex shrink-0 items-center">
              <BreadcrumbMore items={folded()} />
            </li>
          </Show>
          <For each={tail()}>
            {(item, i) => {
              const last = () => i() === tail().length - 1;
              return (
                <>
                  <Sep />
                  {/* The other crumbs keep their names; only the current page shortens to fit */}
                  <li class={cn("flex min-w-0 items-center", last() ? "shrink" : "shrink-0")}>
                    <Crumb item={item} current={last()} />
                  </li>
                </>
              );
            }}
          </For>
        </ol>
      </nav>
    </Show>
  );
}
