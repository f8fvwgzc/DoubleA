/*
 * ReactionBar – ported from affectUI "Reaction Bar" (clean style).
 * Source: https://www.affectui.com/components/reaction-bar
 *         https://github.com/flohoeller/affectui/blob/main/components/reaction-bar-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createMemo, createSignal, For, Show } from "solid-js";
import { cn } from "~/lib/utils";
import { FOCUS } from "../tones";
import { ReactionCount } from "./ReactionCount";

export type ReactionKey = "like" | "comment" | "repost" | "share";

export type ReactionState = { count: number; active?: boolean };

export type ReactionBarProps = {
  /** Starting counts and whether each action is already taken */
  reactions?: Partial<Record<ReactionKey, ReactionState>>;
  /** Called after an action was toggled, with its new state */
  onReact?: (key: ReactionKey, state: Required<ReactionState>) => void;
  /** Hide actions you don't need */
  actions?: ReactionKey[];
  class?: string;
};

const LABELS: Record<ReactionKey, [string, string]> = {
  like: ["Like", "likes"],
  comment: ["Comment", "comments"],
  repost: ["Repost", "reposts"],
  share: ["Share", "shares"],
};
const KEYS = Object.keys(LABELS) as ReactionKey[];

const exact = new Intl.NumberFormat("en");
/** Counts are whole, never negative – NaN, Infinity and the like count as 0 */
const clean = (n: unknown) => (typeof n === "number" && Number.isFinite(n) && n > 0 ? Math.floor(n) : 0);

/** Press pop: shrinks, springs past full size, settles */
const POP: Keyframe[] = [
  { transform: "scale(1)" },
  { transform: "scale(0.75)", offset: 0.35 },
  { transform: "scale(1.12)", offset: 0.7 },
  { transform: "scale(1)" },
];
const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const IDLE =
  "text-black/60 shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.06)] dark:text-white/60 dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.08)] hover:bg-black/[0.03] hover:text-black/90 dark:hover:bg-white/[0.04] dark:hover:text-white/90";
/** Your own reaction: a minimal blue tint with a light blue hairline */
const MINE =
  "bg-[#0060e20d] text-[#0060e2c3] shadow-[inset_0_0_0_0.5px_rgba(0,96,226,0.35)] dark:bg-[#4d8dff24] dark:text-[#4fb0fe] dark:shadow-[inset_0_0_0_0.5px_rgba(77,141,255,0.4)]";

/** Like, comment, repost and share as a row of quiet chips; tapping one marks it as yours */
export function ReactionBar(props: ReactionBarProps) {
  const [state, setState] = createSignal(
    Object.fromEntries(
      KEYS.map((k) => [
        k,
        { count: clean(props.reactions?.[k]?.count), active: props.reactions?.[k]?.active === true },
      ]),
    ) as Record<ReactionKey, Required<ReactionState>>,
  );
  // Only known actions, each once
  const actions = createMemo(() =>
    (Array.isArray(props.actions) ? props.actions : KEYS).filter(
      (k, i, all) => k in LABELS && all.indexOf(k) === i,
    ),
  );

  const toggle = (key: ReactionKey, icon: HTMLElement) => {
    const cur = state()[key];
    const next = { active: !cur.active, count: Math.max(0, cur.count + (cur.active ? -1 : 1)) };
    setState((s) => ({ ...s, [key]: next }));
    if (!reducedMotion()) icon.animate(POP, { duration: 320, easing: "cubic-bezier(0.65, 0, 0.35, 1)" });
    props.onReact?.(key, next);
  };

  return (
    <Show when={actions().length}>
      <div
        // A plain group of toggle buttons – a fieldset would make it a form section
        // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
        role="group"
        aria-label="Reactions"
        class={cn(
          "inline-flex max-w-full flex-wrap items-center gap-1 text-[13px] leading-5 font-medium pointer-coarse:gap-1.5",
          props.class,
        )}
      >
        <For each={actions()}>
          {(key) => {
            let icon!: HTMLSpanElement;
            const s = () => state()[key];
            const [verb, noun] = LABELS[key];
            const label = () =>
              `${verb}${s().count ? `, ${exact.format(s().count)} ${s().count === 1 ? noun.slice(0, -1) : noun}` : ""}`;
            return (
              <button
                type="button"
                data-kind={key}
                aria-pressed={s().active}
                aria-label={label()}
                title={s().count >= 1000 ? `${exact.format(s().count)} ${noun}` : undefined}
                onClick={() => toggle(key, icon)}
                class={cn(
                  "group relative inline-flex h-7 flex-none items-center rounded-[6px] px-2 transition-[background-color,box-shadow,color] duration-150 pointer-coarse:h-9 pointer-coarse:px-2.5",
                  s().active ? MINE : IDLE,
                  FOCUS,
                )}
              >
                <span
                  ref={(el) => (icon = el)}
                  class={cn(
                    "grid size-4 flex-none place-items-center transition-colors duration-150",
                    s().active
                      ? "text-[#0060e2c3] dark:text-[#4fb0fe]"
                      : "text-black/45 group-hover:text-black/90 dark:text-white/45 dark:group-hover:text-white/90",
                  )}
                >
                  <Glyph kind={key} />
                </span>
                <ReactionCount value={s().count} />
              </button>
            );
          }}
        </For>
      </div>
    </Show>
  );
}

/* ---------- Icons: the source's own stroke glyphs; like and comment fill in when the chip is yours ---------- */

const GLYPH: Record<ReactionKey, string> = {
  like: "M19.46 4c-2.68-1.65-5.02-.99-6.43.07-.57.43-.86.65-1.03.65s-.46-.22-1.03-.65C9.56 3.01 7.22 2.35 4.54 4 1.02 6.15.22 13.27 8.34 19.28 9.89 20.43 10.66 21 12 21s2.11-.57 3.66-1.72C23.78 13.27 22.98 6.15 19.46 4Z",
  comment:
    "M12 21.5c5.52 0 10-4.25 10-9.5S17.52 2.5 12 2.5 2 6.75 2 12c0 1.36.3 2.65.84 3.82.15.31.2.66.1 1l-.6 2.23a1.08 1.08 0 0 0 1.6 1.59l2.22-.6c.34-.09.69-.04 1 .1 1.17.55 2.46.86 4.84.86Z",
  repost: "M16.5 3.5 19 6l-2.5 2.5M19 6H8a4 4 0 0 0-4 4v1M7.5 20.5 5 18l2.5-2.5M5 18h11a4 4 0 0 0 4-4v-1",
  share: "M21 3 10.5 13.5M21 3 14.6 20.6a.5.5 0 0 1-.93.05L10.5 13.5 3.35 10.33a.5.5 0 0 1 .05-.93Z",
};

function Glyph(props: { kind: ReactionKey }) {
  const fills = () => props.kind === "like" || props.kind === "comment";
  return (
    <svg
      viewBox="0 0 24 24"
      class="block size-4 fill-none stroke-current [stroke-width:1.65] [stroke-linecap:round] [stroke-linejoin:round]"
      aria-hidden="true"
    >
      <path
        d={GLYPH[props.kind]}
        class={cn(
          fills() && "fill-transparent transition-[fill] duration-150 group-aria-pressed:fill-current",
        )}
      />
    </svg>
  );
}
