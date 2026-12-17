/*
 * SegmentedControl parts – ported from affectUI "Segmented Control" (clean style).
 * Source: https://www.affectui.com/components/segmented-control
 *         https://github.com/flohoeller/affectui/blob/main/components/segmented-control-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Show, type JSX } from "solid-js";
import { cn } from "~/lib/utils";
import { Badge } from "./Badge";

export type SegmentOption<T extends string = string> = {
  value: T;
  label?: JSX.Element;
  icon?: JSX.Element;
  /** A small gray number after the label, e.g. open issues */
  count?: number | string;
  /** A small tinted tag after the label, e.g. "New" */
  badge?: JSX.Element;
  disabled?: boolean;
  /** Accessible name – needed when the option only shows an icon */
  ariaLabel?: string;
  /** With kind="tabs": the id of the panel this tab shows */
  controls?: string;
};

export type SegmentSize = "sm" | "md" | "lg";
export type SegmentVariant = "buttons" | "tray" | "underline";

/** md – 28px chips, 10px sides; sm – 24px; lg – 32px. Tray chips sit 2px inside the track, underline tabs are 6px taller */
export const SEG_SIZE: Record<
  SegmentSize,
  { h: Record<SegmentVariant, string>; px: string; text: string; icon: string; gap: string; inner: string }
> = {
  sm: {
    h: { buttons: "h-6", tray: "h-5", underline: "h-[30px]" },
    px: "px-2",
    text: "text-xs leading-4",
    icon: "size-3.5",
    gap: "gap-1.5",
    inner: "gap-[5px]",
  },
  md: {
    h: { buttons: "h-7", tray: "h-6", underline: "h-[34px]" },
    px: "px-2.5",
    text: "text-[13px] leading-5",
    icon: "size-4",
    gap: "gap-2",
    inner: "gap-1.5",
  },
  lg: {
    h: { buttons: "h-8", tray: "h-7", underline: "h-[38px]" },
    px: "px-3",
    text: "text-[13px] leading-5",
    icon: "size-4",
    gap: "gap-2",
    inner: "gap-1.5",
  },
};

/** The row the options sit in (the radiogroup or the tablist) */
export const trackClass = (v: SegmentVariant, size: SegmentSize, full: boolean) =>
  cn(
    "relative flex w-max min-w-full touch-pan-y select-none [-webkit-tap-highlight-color:transparent]",
    full && "grid w-full auto-cols-fr grid-flow-col",
    v === "buttons" && SEG_SIZE[size].gap,
    v === "tray" && "rounded-lg bg-black/4 p-0.5 dark:bg-white/5",
    v === "underline" && [
      "shadow-[inset_0_-0.5px_0_rgba(0,0,0,0.06)] dark:shadow-[inset_0_-0.5px_0_rgba(255,255,255,0.08)]",
      !full && "gap-5",
    ],
  );

/** One option: one weight in both states – only the color changes, so nothing shifts */
export const optionClass = (v: SegmentVariant, size: SegmentSize) =>
  cn(
    "group/opt relative z-[1] flex shrink-0 cursor-pointer items-center justify-center rounded-[6px] whitespace-nowrap",
    "text-black/60 transition-colors duration-[90ms] dark:text-white/62",
    "data-[active]:text-black/88 dark:data-[active]:text-white/90",
    "data-[disabled]:cursor-not-allowed data-[disabled]:opacity-40",
    SEG_SIZE[size].h[v],
    v === "underline"
      ? "rounded-none hover:not-data-active:not-data-disabled:text-black/75 dark:hover:not-data-active:not-data-disabled:text-white/78"
      : "hover:not-data-active:not-data-disabled:bg-black/3 dark:hover:not-data-active:not-data-disabled:bg-white/4",
    v === "buttons" &&
      "shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.06)] dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.08)]",
  );

/** Side padding: underline tabs hug their text unless they fill the row */
export const padClass = (v: SegmentVariant, size: SegmentSize, full: boolean) =>
  v === "underline" && !full ? "px-0.5" : SEG_SIZE[size].px;

/** The sliding indicator – Kobalte measures and moves it, the look is ours. It gives a little while pressed */
export const indicatorClass = (v: SegmentVariant, tabs: boolean) =>
  cn(
    "pointer-events-none absolute z-0 rounded-[6px] motion-reduce:transition-none",
    "transition-[transform,width,height,scale] duration-200 ease-[cubic-bezier(0.25,0.9,0.3,1)]",
    // Kobalte's radio indicator is placed from the content box, its tab indicator from the padding box
    tabs
      ? ["left-0", v === "tray" ? "inset-y-0.5" : "inset-y-0"]
      : v === "tray"
        ? "top-0.5 left-0.5"
        : "top-0 left-0",
    v === "buttons" && "bg-black/6 group-active/seg:scale-[0.97] dark:bg-white/8",
    v === "tray" && [
      "bg-white group-active/seg:scale-[0.97] dark:bg-[#2c2c2f]",
      "shadow-[0_0_0_0.5px_rgba(0,0,0,0.06),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)]",
      "dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.1),0_1px_2px_rgba(0,0,0,0.4)]",
    ],
    v === "underline" &&
      "rounded-none after:absolute after:inset-x-0 after:bottom-0 after:h-[1.5px] after:rounded-t-[1.5px] after:bg-black/88 dark:after:bg-white/90",
  );

/** 1284 → "1,284"; NaN and Infinity show nothing */
const countText = (c: number | string | undefined) =>
  typeof c === "number" ? (Number.isFinite(c) ? c.toLocaleString("en-US") : undefined) : c || undefined;

/** Icon, label, count and badge of one option */
export function SegmentContent(props: { option: SegmentOption; size: SegmentSize }) {
  const sm = () => props.size === "sm";
  // Without a label or icon the value names the option
  const label = () => props.option.label ?? (props.option.icon ? undefined : String(props.option.value));
  return (
    <span class={cn("inline-flex shrink-0 items-center", SEG_SIZE[props.size].inner)}>
      <Show when={props.option.icon}>
        <span
          aria-hidden="true"
          class={cn(
            "grid shrink-0 place-items-center overflow-hidden text-black/45 transition-colors duration-[90ms] dark:text-white/46 [&_svg]:size-full",
            "group-data-[active]/opt:text-black/88 dark:group-data-[active]/opt:text-white/90",
            SEG_SIZE[props.size].icon,
          )}
        >
          {props.option.icon}
        </span>
      </Show>
      <Show when={label()}>
        <span dir="auto">{label()}</span>
      </Show>
      <Show when={countText(props.option.count)} keyed>
        {(c) => (
          <span
            class={cn(
              "inline-grid place-items-center bg-black/6 font-medium tabular-nums dark:bg-white/8",
              "animate-in duration-200 fade-in-0 slide-in-from-bottom-0.5 motion-reduce:animate-none",
              "group-data-[active]/opt:bg-white group-data-[active]/opt:shadow-[0_0_0_0.5px_rgba(0,0,0,0.06)]",
              "dark:group-data-[active]/opt:bg-[#2c2c2f] dark:group-data-[active]/opt:shadow-[0_0_0_0.5px_rgba(255,255,255,0.08)]",
              sm()
                ? "h-3.5 min-w-3.5 rounded-[4px] px-[3px] text-[10px] leading-[14px]"
                : "h-4 min-w-4 rounded-[5px] px-1 text-[11px] leading-4",
            )}
          >
            {c}
          </span>
        )}
      </Show>
      <Show when={props.option.badge}>
        <Badge tone="info" class={cn(sm() && "h-4 px-[5px] text-[10px]")}>
          {props.option.badge}
        </Badge>
      </Show>
    </span>
  );
}
