/*
 * ProgressTracker – ported from affectUI "Progress Tracker" (clean style).
 * Source: https://www.affectui.com/components/progress-tracker
 *         https://github.com/flohoeller/affectui/blob/main/components/progress-tracker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, createEffect, createMemo, createSignal, on, onCleanup, untrack } from "solid-js";
import { cn } from "~/lib/utils";
import { SURFACE } from "../tones";
import { ProgressTrackerStep, type ProgressStep } from "./ProgressTrackerStep";

export type { ProgressStep } from "./ProgressTrackerStep";

export type ProgressTrackerProps = {
  title?: string;
  steps: ProgressStep[];
  /** Ticks the open steps one after another, then starts over – stops as soon as someone interacts */
  autoPlay?: boolean;
  /** Pause between two automatic steps, in ms */
  interval?: number;
  onChange?: (steps: ProgressStep[]) => void;
  class?: string;
};

// 1284 → "1,284"
const num = new Intl.NumberFormat("en");
const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
const doneIds = (steps: ProgressStep[]) => new Set(steps.filter((s) => s.done).map((s) => s.id));

/** A light band – always lighter than the bar – sweeps across whenever the count changes */
const sweep = (el: HTMLElement) => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  el.animate(
    [
      { backgroundPosition: "120% 0", opacity: 1 },
      { backgroundPosition: "-20% 0", opacity: 0 },
    ],
    { duration: 1400, easing: "ease-out", fill: "both" },
  );
};

/** A checklist with a thin progress bar: tick steps off and watch the bar fill */
export function ProgressTracker(props: ProgressTrackerProps) {
  const [done, setDone] = createSignal<ReadonlySet<string>>(doneIds(props.steps));
  const [playing, setPlaying] = createSignal(!!props.autoPlay);
  const title = () => props.title ?? "Getting started";
  const total = () => props.steps.length;
  const count = createMemo(() => props.steps.filter((s) => done().has(s.id)).length);

  // Steps added later bring their own done state; steps that go away no longer count
  const seen = new Set(props.steps.map((s) => s.id));
  createEffect(
    on(
      () => props.steps,
      (steps) => {
        const fresh = steps.filter((s) => !seen.has(s.id));
        fresh.forEach((s) => seen.add(s.id));
        const add = fresh.filter((s) => s.done).map((s) => s.id);
        if (add.length) setDone((prev) => new Set([...prev, ...add]));
      },
      { defer: true },
    ),
  );

  const toggle = (id: string) => {
    const next = new Set(done());
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setDone(next);
    props.onChange?.(props.steps.map((s) => ({ ...s, done: next.has(s.id) })));
  };

  // Auto play: tick the next open step; when all are done, start over
  createEffect(() => {
    if (!playing()) return;
    const ticked = done();
    untrack(() => {
      const open = props.steps.find((s) => !ticked.has(s.id));
      const wait = props.interval ?? 2200;
      const t = setTimeout(
        () => (open ? toggle(open.id) : setDone(doneIds(props.steps))),
        open ? wait : wait * 2,
      );
      onCleanup(() => clearTimeout(t));
    });
  });
  // Any press or key inside stops the auto play
  const stop = () => setPlaying(false);
  const stopOnInteract = (el: HTMLElement) => {
    el.addEventListener("pointerdown", stop);
    el.addEventListener("keydown", stop);
  };

  return (
    <div
      ref={stopOnInteract}
      class={cn(
        "@container w-full max-w-[340px] px-1.5 pt-3.5 pb-1.5 text-[13px] leading-5 antialiased",
        "animate-in animation-duration-520 fade-in-0 slide-in-from-bottom-2 motion-reduce:animate-none",
        EASE,
        SURFACE,
        props.class,
      )}
      data-complete={count() === total() || undefined}
    >
      <div class="flex items-baseline justify-between gap-3 px-2.5 @max-[300px]:px-2">
        <h3
          class="m-0 min-w-0 truncate text-[15px] leading-6 font-medium text-foreground"
          dir="auto"
          title={title()}
        >
          {title()}
        </h3>
        <span
          class="text-xs leading-4 whitespace-nowrap text-black/45 tabular-nums dark:text-white/46"
          aria-hidden="true"
        >
          {/* The number rolls in from below whenever it changes */}
          <For each={[count()]}>
            {(n) => (
              <span
                class={cn(
                  "inline-block animate-in text-foreground/90 animation-duration-560 fade-in-0 slide-in-from-bottom-[60%] motion-reduce:animate-none",
                  EASE,
                )}
              >
                {num.format(n)}
              </span>
            )}
          </For>
          /{num.format(total())}
        </span>
      </div>

      <progress
        class="sr-only"
        aria-label={title()}
        max={total()}
        value={count()}
        aria-valuetext={`${num.format(count())} of ${num.format(total())} done`}
      />
      {/* A thin blue bar on a gray track */}
      <div
        aria-hidden="true"
        class="relative mx-2.5 mt-2.5 mb-2 h-1 overflow-hidden rounded-[2px] bg-black/[0.06] @max-[300px]:mx-2 dark:bg-white/[0.08]"
      >
        <span
          class={cn(
            "absolute inset-0 origin-left overflow-hidden rounded-[inherit] bg-[#0060e2c3] transition-transform duration-[1100ms] motion-reduce:transition-none dark:bg-[#4fb0fe]",
            EASE,
          )}
          style={{ transform: `scaleX(${total() ? count() / total() : 0})` }}
        >
          <For each={[count()]}>
            {() => (
              <span
                ref={sweep}
                class="absolute inset-0 bg-[linear-gradient(90deg,transparent_30%,rgba(255,255,255,0.82)_50%,transparent_70%)] bg-size-[220%_100%] bg-no-repeat opacity-0 dark:bg-[linear-gradient(90deg,transparent_30%,#fff_50%,transparent_70%)]"
              />
            )}
          </For>
        </span>
      </div>

      <ul class="m-0 grid list-none grid-cols-[minmax(0,1fr)] p-0">
        <For each={props.steps}>
          {(step, i) => (
            <ProgressTrackerStep
              step={step}
              index={i()}
              checked={done().has(step.id)}
              onToggle={() => toggle(step.id)}
            />
          )}
        </For>
      </ul>
    </div>
  );
}
