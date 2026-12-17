/*
 * Skeleton, Loading – ported from affectUI "Skeleton" (clean style).
 * Source: https://www.affectui.com/components/skeleton
 *         https://github.com/flohoeller/affectui/blob/main/components/skeleton-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA. The sheen uses the Web Animations API, so no global CSS is needed.
 */
import { onCleanup, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

type Length = number | string;
const len = (v: Length | undefined) => (typeof v === "number" ? `${v}px` : v);

export type SkeletonProps = Omit<JSX.HTMLAttributes<HTMLSpanElement>, "children" | "style"> & {
  width?: Length;
  /** The shape's own height */
  height?: Length;
  /** Corner radius – "50%" for a circle */
  radius?: Length;
  /** Sit the shape in a box one text line tall (true = 1lh, or a length), so a row keeps its height */
  line?: boolean | Length;
};

const reduced = () =>
  typeof matchMedia !== "undefined" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Every sheen starts on the same clock, so a whole list sweeps as one */
function sweep(el: HTMLElement) {
  if (reduced() || !el.animate) return;
  const anim = el.animate(
    [{ translate: "-100% 0" }, { translate: "100% 0", offset: 0.6 }, { translate: "100% 0" }],
    { duration: 1600, iterations: Infinity, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
  );
  anim.startTime = 0;
  onCleanup(() => anim.cancel());
}

/** A gray shape that stands in for text, an avatar or a button while the data loads */
export function Skeleton(props: SkeletonProps) {
  const [l, rest] = splitProps(props, ["width", "height", "radius", "line", "class"]);
  const bar = () => (
    <span
      aria-hidden="true"
      class={cn(
        "relative block max-w-full shrink-0 overflow-hidden rounded-md bg-black/[0.06] dark:bg-white/[0.09]",
        !l.line && l.class,
      )}
      style={{ width: len(l.width ?? "100%"), height: len(l.height ?? 12), "border-radius": len(l.radius) }}
      {...(l.line ? {} : rest)}
    >
      <span
        ref={sweep}
        class="absolute inset-0 -translate-x-full bg-linear-to-r from-transparent via-white/70 to-transparent dark:via-white/[0.06]"
      />
    </span>
  );
  return (
    <Show when={l.line} fallback={bar()}>
      <span
        aria-hidden="true"
        class={cn("flex max-w-full min-w-0 items-center", l.class)}
        style={{ height: l.line === true ? "1lh" : len(l.line as Length) }}
        {...rest}
      >
        {bar()}
      </span>
    </Show>
  );
}

/** Wraps the skeletons of one area: tells screen readers it is busy, fades in 150ms late so fast loads never flash */
export function Loading(props: JSX.OutputHTMLAttributes<HTMLOutputElement> & { label?: string }) {
  const [l, rest] = splitProps(props, ["label", "class", "children"]);
  return (
    <output
      aria-busy="true"
      aria-label={l.label ?? "Loading"}
      class={cn(
        "animate-in duration-300 [animation-delay:150ms] [animation-fill-mode:both] fade-in",
        l.class,
      )}
      {...rest}
    >
      {l.children}
    </output>
  );
}
