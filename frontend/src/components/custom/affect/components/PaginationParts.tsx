/*
 * Pagination parts – ported from affectUI "Pagination" (clean style).
 * Source: https://www.affectui.com/components/pagination
 *         https://github.com/flohoeller/affectui/blob/main/components/pagination-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { ChevronLeft, ChevronRight } from "lucide-solid";
import { Show } from "solid-js";
import { Select } from "~/components/ui/select";
import { cn } from "~/lib/utils";

export const fmt = new Intl.NumberFormat("en-US");

/**
 * The page numbers – always the same number of slots once there are more pages than fit (first, last, the current
 * with its siblings and a … on either side), so the row never changes width. 0 stands for …
 */
const run = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => from + i);

export function pageSlots(page: number, count: number, sib: number): number[] {
  const n = 2 * sib + 5;
  if (count <= n) return run(1, count);
  if (page - sib <= 3) return [...run(1, n - 2), 0, count];
  if (page + sib >= count - 2) return [1, 0, ...run(count - (n - 3), count)];
  return [1, 0, ...run(page - sib, page + sib), 0, count];
}

const BTN = cn(
  "relative inline-grid h-7 cursor-pointer place-items-center rounded-md border-0 bg-transparent p-0 font-[inherit] text-black/60 select-none dark:text-white/62",
  "transition-colors duration-[120ms] motion-reduce:transition-none pointer-coarse:h-9",
  "hover:not-aria-disabled:bg-black/4 hover:not-aria-disabled:text-black/88 dark:hover:not-aria-disabled:bg-white/6 dark:hover:not-aria-disabled:text-white/90",
  "outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0060e2b3]",
  "aria-disabled:cursor-default",
);

/** Previous or next – stays focusable when there is nowhere to go (aria-disabled) */
export function PageStep(props: { dir: "prev" | "next"; off: boolean; onClick: () => void }) {
  return (
    <li class="flex">
      <button
        type="button"
        aria-label={props.dir === "prev" ? "Previous page" : "Next page"}
        aria-disabled={props.off || undefined}
        onClick={() => props.onClick()}
        class={cn(BTN, "w-7 text-black/45 aria-disabled:opacity-40 dark:text-white/45 pointer-coarse:w-9")}
      >
        <Show when={props.dir === "prev"} fallback={<ChevronRight class="size-3.5 rtl:-scale-x-100" />}>
          <ChevronLeft class="size-3.5 rtl:-scale-x-100" />
        </Show>
      </button>
    </li>
  );
}

/** One page number – the page you're on gets a gray fill, like an active tab; every number as wide as the longest */
export function PageNumber(props: {
  page: number;
  current: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <li class="flex">
      <button
        type="button"
        data-page={props.page}
        aria-label={`Page ${fmt.format(props.page)}`}
        aria-current={props.current ? "page" : undefined}
        aria-disabled={props.disabled || undefined}
        onClick={() => props.onClick()}
        class={cn(
          BTN,
          "min-w-[max(28px,calc(var(--pg-digits,1)*1ch+14px))] px-[7px] pointer-coarse:min-w-9",
          "aria-[current=page]:cursor-default aria-[current=page]:bg-black/6 aria-[current=page]:font-medium aria-[current=page]:text-black/88",
          "dark:aria-[current=page]:bg-white/9 dark:aria-[current=page]:text-white/90",
        )}
      >
        {fmt.format(props.page)}
      </button>
    </li>
  );
}

export const PageGap = () => (
  <li
    aria-hidden="true"
    class="grid h-7 min-w-5 place-items-center text-black/27 select-none dark:text-white/28"
  >
    …
  </li>
);

/** "21–40 of 1,284", or "Page 2 of 9" when the total rows are unknown – read out when it changes */
export function PageRange(props: {
  rows: number | null;
  first: number;
  last: number;
  page: number;
  count: number;
}) {
  const of = <span class="text-black/45 dark:text-white/45">of</span>;
  return (
    <span aria-live="polite" aria-atomic="true" class="text-black/60 dark:text-white/62">
      <Show
        when={props.rows != null}
        fallback={
          <>
            Page {fmt.format(props.page)} {of} {fmt.format(props.count)}
          </>
        }
      >
        <Show when={props.rows !== 0} fallback="0 of 0">
          {fmt.format(props.first)}–{fmt.format(props.last)} {of} {fmt.format(props.rows!)}
        </Show>
      </Show>
    </span>
  );
}

/** Rows per page: a quiet label and a small white field */
export function RowsPerPage(props: {
  sizes: number[];
  size: number;
  disabled?: boolean;
  onChange: (size: number) => void;
}) {
  return (
    <div class={cn("inline-flex items-center gap-2", props.disabled && "pointer-events-none opacity-50")}>
      <span aria-hidden="true">Rows per page</span>
      <Select
        aria-label="Rows per page"
        options={props.sizes.map((s) => ({ value: s, label: fmt.format(s) }))}
        value={props.size}
        onChange={(s) => props.onChange(s)}
        class={cn(
          "h-7 w-auto gap-1.5 border-0 bg-white py-0 pr-2 pl-2.5 text-[13px] font-medium text-black/88 dark:bg-[#1b1b1e] dark:text-white/90",
          "shadow-[0_0_0_0.5px_rgba(0,0,0,0.06),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)]",
          "dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.1),0_1px_2px_rgba(0,0,0,0.4)]",
        )}
      />
    </div>
  );
}
