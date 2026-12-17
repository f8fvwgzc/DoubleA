/*
 * Spinner – ported from affectUI "Spinner" (clean style).
 * Source: https://www.affectui.com/components/spinner
 *         https://github.com/flohoeller/affectui/blob/main/components/spinner-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type SpinnerProps = Omit<
  JSX.SvgSVGAttributes<SVGSVGElement>,
  "children" | "width" | "height" | "viewBox"
> & {
  /** Width and height in px */
  size?: number;
  /** Announced as a status – leave it out when text next to it already says what happens */
  label?: string;
};

/** A small arc turning on a faint ring, drawn in the text color. Slows down (never stops) for reduced motion. */
export function Spinner(props: SpinnerProps) {
  const [l, rest] = splitProps(props, ["size", "label", "class"]);
  return (
    <svg
      {...rest}
      viewBox="0 0 16 16"
      width={l.size ?? 14}
      height={l.size ?? 14}
      role={l.label ? "status" : undefined}
      aria-label={l.label}
      aria-hidden={l.label ? undefined : true}
      class={cn(
        "inline-block shrink-0 animate-spin align-middle [animation-duration:800ms] motion-reduce:[animation-duration:2400ms]",
        l.class,
      )}
    >
      <circle
        cx="8"
        cy="8"
        r="6"
        fill="none"
        stroke="currentColor"
        stroke-opacity="0.18"
        stroke-width="1.8"
      />
      <path
        d="M8 2a6 6 0 0 1 6 6"
        fill="none"
        stroke="currentColor"
        stroke-width="1.8"
        stroke-linecap="round"
      />
    </svg>
  );
}
