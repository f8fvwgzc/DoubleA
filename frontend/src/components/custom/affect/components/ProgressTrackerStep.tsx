/*
 * ProgressTrackerStep – ported from affectUI "Progress Tracker" (clean style).
 * Source: https://www.affectui.com/components/progress-tracker
 *         https://github.com/flohoeller/affectui/blob/main/components/progress-tracker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Show, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type ProgressStep = {
  id: string;
  label: string;
  done?: boolean;
  /** Small icon on the right, e.g. the kind of work the step is */
  icon?: JSX.Element;
};

export type ProgressTrackerStepProps = {
  step: ProgressStep;
  /** Its place in the list – the rows fade up one after another */
  index: number;
  checked: boolean;
  onToggle: () => void;
};

const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
const QUIET = "text-black/45 dark:text-white/46";

/** One row of the tracker: a native checkbox under a ring that fills blue, and a label that gets struck through */
export function ProgressTrackerStep(props: ProgressTrackerStepProps) {
  return (
    <li
      class={cn(
        "relative animate-in animation-duration-640 fade-in-0 fill-mode-both blur-in-[3px] slide-in-from-bottom-2 motion-reduce:animate-none",
        EASE,
      )}
      style={{ "--tw-animation-delay": `${180 + Math.min(props.index, 12) * 90}ms` }}
    >
      <label
        class={cn(
          "group/step flex w-full cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-1.5 text-start text-[13px] leading-5",
          "transition-colors duration-100 ease-out hover:bg-black/[0.03] @max-[300px]:px-2 dark:hover:bg-white/[0.04] pointer-coarse:py-2.5",
          "has-focus-visible:ring-2 has-focus-visible:ring-[#0060e2b3] has-focus-visible:ring-inset",
        )}
      >
        <input type="checkbox" class="sr-only" checked={props.checked} onChange={() => props.onToggle()} />
        {/* A hairline ring that fills blue and pops, then the tick draws itself */}
        <span
          aria-hidden="true"
          class={cn(
            "grid size-4 flex-none place-items-center rounded-full shadow-[inset_0_0_0_1px_rgba(0,0,0,0.2)] transition-[background-color,box-shadow] duration-200 dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.24)]",
            "group-has-checked/step:animate-in group-has-checked/step:bg-[#0060e2c3] group-has-checked/step:shadow-none group-has-checked/step:animation-duration-560 group-has-checked/step:zoom-in-90 dark:group-has-checked/step:bg-[#4fb0fe]",
            "ease-[cubic-bezier(0.34,1.56,0.64,1)] motion-reduce:animate-none",
          )}
        >
          <svg
            viewBox="0 0 24 24"
            class={cn(
              "size-3 fill-none stroke-white [stroke-width:2.2] [stroke-dasharray:1] [stroke-dashoffset:1] [stroke-linecap:round] [stroke-linejoin:round]",
              "transition-[stroke-dashoffset] duration-100 ease-in group-has-checked/step:delay-150 group-has-checked/step:duration-[420ms] group-has-checked/step:[stroke-dashoffset:0]",
            )}
          >
            <path d="M6.5 12.5l3.5 3.5 7.5-8" pathLength={1} />
          </svg>
        </span>
        {/* Grays out while a thin line strikes through it; an empty label keeps the row's height */}
        <span
          class="min-w-0 flex-1 truncate transition-colors duration-300 group-has-checked/step:text-black/45 dark:group-has-checked/step:text-white/46"
          title={props.step.label || undefined}
        >
          <span
            dir="auto"
            class={cn(
              "bg-[linear-gradient(currentColor,currentColor)] bg-size-[0%_1px] bg-position-[0_60%] bg-no-repeat transition-[background-size] duration-[380ms]",
              "group-has-checked/step:bg-size-[100%_1px] group-has-checked/step:delay-200 group-has-checked/step:duration-[620ms]",
              EASE,
            )}
          >
            {props.step.label || " "}
          </span>
        </span>
        <Show when={props.step.icon}>
          <span
            aria-hidden="true"
            class={cn(
              "grid size-4 flex-none place-items-center overflow-hidden transition-opacity duration-300 group-has-checked/step:opacity-45 [&>:is(svg,img)]:size-full [&>:is(svg,img)]:object-contain",
              QUIET,
            )}
          >
            {props.step.icon}
          </span>
        </Show>
      </label>
    </li>
  );
}
