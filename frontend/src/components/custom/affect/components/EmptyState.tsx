/*
 * EmptyState – ported from affectUI "Empty State" (clean style).
 * Source: https://www.affectui.com/components/empty-state
 *         https://github.com/flohoeller/affectui/blob/main/components/empty-state-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA. Icons come from lucide-solid.
 */
import { Show, splitProps, type JSX } from "solid-js";
import { FileText } from "lucide-solid";
import { cn } from "~/lib/utils";

export type EmptyStateProps = Omit<JSX.HTMLAttributes<HTMLDivElement>, "title"> & {
  /** What's empty, e.g. "No issues yet" */
  title: JSX.Element;
  /** One line on what will show up here, or how to get there */
  text?: JSX.Element;
  /** The first step – usually a small secondary button; several sit in a row */
  action?: JSX.Element;
  /** The glyph on the tile. Defaults to a file; null shows no tile */
  icon?: JSX.Element | null;
  /** Without the frame – for a panel or page where it is the only content */
  bare?: boolean;
  /** Fills its parent's height and centres itself in it */
  tall?: boolean;
};

/** What a list, table or panel shows while there is nothing in it */
export function EmptyState(props: EmptyStateProps) {
  const [l, rest] = splitProps(props, ["title", "text", "action", "icon", "bare", "tall", "class"]);
  const icon = () => (l.icon === undefined ? <FileText /> : l.icon);
  return (
    <div
      class={cn(
        "flex min-w-0 flex-col items-center text-center text-[13px] leading-5",
        !l.bare &&
          "rounded-xl bg-black/[0.02] px-[18px] pt-9 pb-10 shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.06)] sm:px-6 sm:pt-12 sm:pb-[52px] dark:bg-white/[0.03] dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.08)]",
        l.tall && "min-h-full justify-center",
        l.class,
      )}
      {...rest}
    >
      <Show when={icon()}>
        <span
          aria-hidden="true"
          class="mb-4 grid size-[42px] shrink-0 place-items-center rounded-[11px] bg-black/[0.04] text-black/45 dark:bg-white/[0.06] dark:text-white/45 [&_svg]:size-[18px] [&_svg]:stroke-[1.5]"
        >
          {icon()}
        </span>
      </Show>
      <p class="m-0 max-w-full font-medium [overflow-wrap:anywhere]">{l.title}</p>
      <Show when={l.text != null && l.text !== false}>
        <p class="mt-1 mb-0 max-w-[430px] text-balance text-black/45 dark:text-white/45">{l.text}</p>
      </Show>
      <Show when={l.action != null && l.action !== false}>
        <div class="mt-[18px] flex flex-wrap justify-center gap-2">{l.action}</div>
      </Show>
    </div>
  );
}
