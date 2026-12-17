/*
 * TipsPanel – ported from affectUI "Tips Panel" (clean style).
 * Source: https://www.affectui.com/components/tips-panel
 *         https://github.com/flohoeller/affectui/blob/main/components/tips-panel-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, Show, createMemo, createSignal, type JSX, type ParentProps } from "solid-js";
import { cn } from "~/lib/utils";
import { FOCUS, HAIRLINE, MUTED, SURFACE, SURFACE_HOVER, TONE } from "../tones";

export type Tip = {
  id: string;
  title: string;
  /** Short explanation – may contain a <TipKbd> */
  description: JSX.Element;
  /** Button text */
  action: string;
  /** Text after the action was taken, e.g. "Enabled" */
  doneLabel?: string;
  /** Shows the action as the dark button – use once for the most important tip */
  primary?: boolean;
  onAction?: () => void;
};

export type TipsPanelProps = {
  title?: string;
  tips: Tip[];
  /** Shows the Close button in the footer */
  onClose?: () => void;
  closeLabel?: string;
  class?: string;
};

const num = new Intl.NumberFormat("en");
const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";

/** A long label wraps inside the tile instead of leaving it; one line stays 28px */
const BUTTON = cn(
  "inline-flex min-h-7 max-w-full cursor-pointer items-center rounded-md px-2.5 py-1 text-start text-[13px] leading-5 font-medium wrap-anywhere",
  "transition-[box-shadow,background-color,transform] duration-150 active:scale-[0.98] motion-reduce:transition-none pointer-coarse:min-h-[34px]",
  FOCUS,
);
/** Secondary: white with the card shadow */
const SECONDARY = cn(BUTTON, SURFACE, SURFACE_HOVER, "rounded-md text-foreground dark:bg-[#232326]");
/** Primary: the dark chip */
const PRIMARY = cn(
  BUTTON,
  "bg-black/[0.88] text-[#fcfcfc] hover:bg-black/80 dark:bg-white/90 dark:text-[#1c1c1e] dark:hover:bg-white/80",
);

/** A panel of short tips, each with one action; taking it marks the tip done. Only the tip list scrolls. */
export function TipsPanel(props: TipsPanelProps) {
  const [done, setDone] = createSignal<ReadonlySet<string>>(new Set());
  // Tips that share an id still get their own key, so marking one never marks the other
  const keyed = createMemo(() => {
    const seen = new Map<string, number>();
    return props.tips.map((tip) => {
      const n = seen.get(tip.id) ?? 0;
      seen.set(tip.id, n + 1);
      return { tip, key: n ? `${tip.id}#${n}` : tip.id };
    });
  });
  // Only tips that are still in the list count
  const doneCount = () => keyed().filter((k) => done().has(k.key)).length;
  const title = () => props.title ?? "Tips";
  const take = (key: string, tip: Tip) => {
    setDone((d) => new Set(d).add(key));
    tip.onAction?.();
  };

  return (
    <section
      aria-label={title()}
      class={cn("flex w-full max-w-[760px] flex-col text-[13px] leading-5 antialiased", SURFACE, props.class)}
    >
      <header class={cn("flex items-center justify-between gap-3 border-b-[0.5px] px-4 py-3", HAIRLINE)}>
        <h3 class="m-0 min-w-0 text-[15px] leading-6 font-medium wrap-anywhere text-foreground" dir="auto">
          {title()}
        </h3>
        <span
          class="flex-none text-xs leading-4 whitespace-nowrap text-black/45 tabular-nums dark:text-white/46"
          aria-live="polite"
        >
          {num.format(doneCount())}/{num.format(props.tips.length)} done
        </span>
      </header>

      <div class="@container max-h-[420px] [scrollbar-width:thin] overflow-y-auto">
        <ul class="m-0 grid list-none grid-cols-1 gap-2 p-3 @min-[381px]:grid-cols-2 @min-[561px]:grid-cols-3">
          <For each={keyed()}>
            {(k, i) => {
              const isDone = () => done().has(k.key);
              return (
                <li
                  class={cn(
                    "flex flex-col items-start rounded-lg p-3 shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.06)] transition-colors duration-[260ms] dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.08)]",
                    "animate-in animation-duration-480 fade-in-0 fill-mode-both slide-in-from-bottom-1 motion-reduce:animate-none",
                    EASE,
                    isDone() && "bg-black/[0.015] dark:bg-white/[0.03]",
                  )}
                  style={{ "--tw-animation-delay": `${80 + Math.min(i(), 12) * 50}ms` }}
                >
                  <p class="m-0 max-w-full text-start font-medium wrap-anywhere text-foreground" dir="auto">
                    {k.tip.title}
                  </p>
                  <p
                    class={cn(
                      "mt-0.5 mb-3 max-w-full flex-1 text-start wrap-anywhere whitespace-pre-line",
                      MUTED,
                    )}
                    dir="auto"
                  >
                    {k.tip.description}
                  </p>
                  <Show
                    when={!isDone()}
                    fallback={
                      <output
                        class={cn(
                          "inline-flex min-h-7 max-w-full items-center gap-1.5 font-medium wrap-anywhere pointer-coarse:min-h-[34px]",
                          "animate-in animation-duration-360 fade-in-0 zoom-in-[0.94] motion-reduce:animate-none",
                          EASE,
                          TONE.success.fg,
                        )}
                      >
                        <CheckIcon />
                        {k.tip.doneLabel ?? "Done"}
                      </output>
                    }
                  >
                    <button
                      type="button"
                      class={k.tip.primary ? PRIMARY : SECONDARY}
                      onClick={() => take(k.key, k.tip)}
                    >
                      {k.tip.action}
                    </button>
                  </Show>
                </li>
              );
            }}
          </For>
        </ul>
      </div>

      <Show when={props.onClose}>
        <footer class={cn("flex justify-end border-t-[0.5px] p-2", HAIRLINE)}>
          <button type="button" class={SECONDARY} onClick={() => props.onClose?.()}>
            {props.closeLabel ?? "Close"}
          </button>
        </footer>
      </Show>
    </section>
  );
}

/** A keyboard key inside a tip's description, e.g. <TipKbd>C</TipKbd> */
export function TipKbd(props: ParentProps) {
  return (
    <kbd
      class={cn(
        SURFACE,
        "inline-grid h-[18px] min-w-5 place-items-center rounded-[5px] px-[5px] align-[1px] font-sans text-[11px] leading-none font-medium text-foreground",
      )}
    >
      {props.children}
    </kbd>
  );
}

/** A filled circle with a white tick */
const CheckIcon = () => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" class="flex-none">
    <circle cx="8" cy="8" r="6.5" fill="currentColor" />
    <path
      d="m5.6 8.1 1.7 1.7 3.2-3.4"
      fill="none"
      stroke="#fff"
      stroke-width="1.3"
      stroke-linecap="round"
      stroke-linejoin="round"
    />
  </svg>
);
