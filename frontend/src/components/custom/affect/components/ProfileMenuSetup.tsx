/*
 * ProfileMenu setup row – ported from affectUI "Profile Menu" (clean style).
 * Source: https://www.affectui.com/components/profile-menu
 *         https://github.com/flohoeller/affectui/blob/main/components/profile-menu-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { DropdownMenu } from "@kobalte/core/dropdown-menu";
import { ArrowRight } from "lucide-solid";
import { createSignal, onCleanup, onMount, Show } from "solid-js";
import { cn } from "~/lib/utils";
import { HAIRLINE } from "../tones";

export type ProfileSetup = {
  /** Steps finished so far */
  done: number;
  total: number;
  /** The next open step, shown as a shortcut under the bar */
  next?: string;
  onContinue?: () => void;
};

// Counts get separators; anything that isn't a finite number reads as 0
const count = new Intl.NumberFormat("en");
const finite = (n: unknown) => (typeof n === "number" && Number.isFinite(n) ? n : 0);

/** A menu row of the card */
export const PROFILE_ROW = cn(
  "group/row flex w-full cursor-pointer items-center rounded-[6px] px-2 text-black/88 outline-none select-none dark:text-white/90",
  "transition-colors duration-[140ms] data-[highlighted]:bg-black/6 data-[highlighted]:duration-[60ms] dark:data-[highlighted]:bg-white/8",
  "active:bg-black/8 motion-reduce:transition-none dark:active:bg-white/10",
);
/** Compact setup progress as the last row of the card: count, bar and the next step */
export function SetupProgress(props: ProfileSetup) {
  const total = () => Math.max(0, finite(props.total));
  const done = () => Math.min(total(), Math.max(0, finite(props.done)));
  const ratio = () => (total() > 0 ? done() / total() : 0);
  // The bar fills up once the card is on screen
  const [filled, setFilled] = createSignal(false);
  onMount(() => {
    const frame = requestAnimationFrame(() => setFilled(true));
    onCleanup(() => cancelAnimationFrame(frame));
  });
  return (
    <div
      class={cn("-mx-1 mt-1 -mb-1 border-t-[0.5px] px-3 pt-2.5", HAIRLINE, props.next ? "pb-1.5" : "pb-3")}
    >
      <div class="flex items-center justify-between gap-2 text-xs leading-4">
        <span class="font-medium text-black/60 dark:text-white/62">Profile setup</span>
        <span class="text-black/45 tabular-nums dark:text-white/46">
          {count.format(done())}/{count.format(total())}
        </span>
      </div>
      <progress class="sr-only" aria-label="Profile setup" max={100} value={Math.round(ratio() * 100)} />
      <span
        aria-hidden="true"
        class="mt-2 block h-1 overflow-hidden rounded-[2px] bg-black/6 dark:bg-white/10"
      >
        <span
          class="block h-full origin-left rounded-[inherit] bg-[#0060e2c3] transition-transform delay-150 duration-[900ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none dark:bg-[#4fb0fe]"
          style={{ transform: `scaleX(${filled() ? ratio() : 0})` }}
        />
      </span>
      <Show when={props.next && done() < total()}>
        <DropdownMenu.Item
          onSelect={() => props.onContinue?.()}
          class={cn(PROFILE_ROW, "-mx-2 mt-1.5 h-7 w-[calc(100%+16px)] gap-2 pointer-coarse:h-9")}
        >
          <span dir="auto" title={props.next} class="min-w-0 flex-1 truncate">
            <span class="text-black/45 dark:text-white/46">Next:</span> {props.next}
          </span>
          <ArrowRight
            class={cn(
              "size-4 shrink-0 stroke-[1.25] text-black/45 transition-[color,translate] duration-200 rtl:-scale-x-100 dark:text-white/46",
              "group-data-[highlighted]/row:translate-x-0.5 group-data-[highlighted]/row:text-black/88 dark:group-data-[highlighted]/row:text-white/90",
            )}
          />
        </DropdownMenu.Item>
      </Show>
    </div>
  );
}
