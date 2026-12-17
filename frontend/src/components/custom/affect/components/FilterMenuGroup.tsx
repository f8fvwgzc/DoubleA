/*
 * FilterMenuGroup – one collapsible group of FilterMenu, ported from affectUI "Filter Menu" (clean style).
 * Source: https://www.affectui.com/components/filter-menu
 *         https://github.com/flohoeller/affectui/blob/main/components/filter-menu-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, Show } from "solid-js";
import { Check, ChevronDown } from "lucide-solid";
import { cn } from "~/lib/utils";
import { HAIRLINE } from "../tones";
import type { FilterGroup } from "./FilterMenu";

export type FilterMenuGroupProps = {
  group: FilterGroup;
  /** Position of the group – row keys are built from positions, so repeated ids stay reachable */
  index: number;
  /** Id prefix for aria-controls */
  uid: string;
  open: boolean;
  /** The row key that holds the roving tab stop, e.g. "g:0" or "o:0:2" */
  focus: string | null;
  isOn: (optionId: string) => boolean;
  onToggle: (optionId: string) => void;
  onToggleGroup: () => void;
  onFocusRow: (key: string) => void;
};

const EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";
/** Hover comes in crisp and fades out when the pointer moves on */
const ROW = cn(
  "flex h-8 w-full items-center gap-2 rounded-[6px] text-left transition-colors duration-150 outline-none hover:bg-black/[0.03] hover:duration-75 focus-visible:ring-2 focus-visible:ring-[#0060e2b3] focus-visible:ring-inset dark:hover:bg-white/[0.04] pointer-coarse:h-11",
);

/** A group header that folds its options open, and the options as checkboxes */
export function FilterMenuGroup(props: FilterMenuGroupProps) {
  const gKey = () => `g:${props.index}`;
  const count = () =>
    props.group.options.filter((o, i, all) => props.isOn(o.id) && all.findIndex((x) => x.id === o.id) === i)
      .length;
  const panel = () => `${props.uid}-${props.index}`;

  return (
    <section>
      <button
        type="button"
        data-key={gKey()}
        tabIndex={props.focus === gKey() || (props.focus === null && props.index === 0) ? 0 : -1}
        aria-expanded={props.open}
        aria-controls={panel()}
        onFocus={() => props.onFocusRow(gKey())}
        onClick={() => props.onToggleGroup()}
        class={cn(ROW, "px-2")}
      >
        <ChevronDown
          class={cn(
            "size-4 flex-none text-black/45 transition-transform duration-[260ms] dark:text-white/50",
            EASE,
            !props.open && "-rotate-90",
          )}
          strokeWidth={1.5}
        />
        <span class="min-w-0 truncate font-medium" dir="auto" title={props.group.label}>
          {props.group.label}
        </span>
        <span class="flex-none text-xs leading-4 text-black/30 tabular-nums dark:text-white/30">
          {props.group.options.length.toLocaleString("en-US")}
        </span>
        <span
          aria-live="polite"
          class="ml-auto inline-flex flex-none overflow-hidden text-xs leading-4 whitespace-nowrap text-black/45 tabular-nums dark:text-white/45"
        >
          <Show when={count()} keyed>
            {(n) => (
              <span
                class={`inline-block animate-in duration-300 fill-mode-both fade-in slide-in-from-bottom-[60%] ${EASE} motion-reduce:animate-none`}
              >
                {`${n} filter${n === 1 ? "" : "s"}`}
              </span>
            )}
          </Show>
        </span>
      </button>

      {/* Opens and closes by animating its grid row from 0 to the content height */}
      <div
        id={panel()}
        // The options of one group, named by it – a fieldset would make it a form section
        // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
        role="group"
        aria-label={props.group.label}
        class={cn(
          "grid transition-[grid-template-rows] duration-[320ms] motion-reduce:transition-none",
          EASE,
          props.open ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
        )}
      >
        <div
          inert={!props.open}
          class={cn(
            "grid min-h-0 grid-cols-[minmax(0,1fr)] overflow-hidden transition-[opacity,padding] duration-[220ms,320ms]",
            // A long list scrolls inside the open group, so the card keeps a sane height
            props.open ? "max-h-80 overflow-y-auto overscroll-contain pb-1 opacity-100" : "p-0 opacity-0",
          )}
        >
          <For each={props.group.options}>
            {(o, oi) => {
              const key = () => `o:${props.index}:${oi()}`;
              const on = () => props.isOn(o.id);
              return (
                <button
                  type="button"
                  // A row of the roving arrow-key list, like the source – a native checkbox brings its own Space handling
                  // oxlint-disable-next-line jsx-a11y/prefer-tag-over-role
                  role="checkbox"
                  aria-checked={on()}
                  data-key={key()}
                  tabIndex={props.open && props.focus === key() ? 0 : -1}
                  onFocus={() => props.onFocusRow(key())}
                  onClick={() => props.onToggle(o.id)}
                  class={cn(ROW, "pr-2 pl-8")}
                >
                  {/* 14px with a hairline, blue when picked; the check draws itself in from its short end */}
                  <span
                    aria-hidden="true"
                    class={cn(
                      "grid size-3.5 flex-none place-items-center rounded-[4px] transition-[background-color,box-shadow] duration-150 pointer-coarse:size-[18px]",
                      on()
                        ? "bg-[#0060e2c3] dark:bg-[#4fb0fe]"
                        : "bg-background shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.22),0_1px_1px_0_rgba(0,0,0,0.04)] dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.28)]",
                    )}
                  >
                    <Check
                      strokeWidth={2.5}
                      class={cn(
                        "size-3 text-white [&_path]:transition-[stroke-dashoffset] [&_path]:duration-[240ms] [&_path]:[stroke-dasharray:24] motion-reduce:[&_path]:transition-none",
                        on()
                          ? "[&_path]:delay-[40ms] [&_path]:[stroke-dashoffset:0]"
                          : "[&_path]:[stroke-dashoffset:-24]",
                      )}
                    />
                  </span>
                  <Show when={o.color}>
                    <i
                      aria-hidden="true"
                      class="size-2 flex-none rounded-[3px]"
                      style={{ background: o.color }}
                    />
                  </Show>
                  <span class="min-w-0 truncate text-start" dir="auto" title={o.label}>
                    {o.label}
                  </span>
                </button>
              );
            }}
          </For>
        </div>
      </div>
    </section>
  );
}

const KBD =
  "inline-grid h-4 min-w-4 place-items-center rounded-[4px] bg-background px-1 font-sans text-[10px] leading-4 font-medium text-black/60 shadow-[0_0_0_0.5px_rgba(0,0,0,0.06),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] dark:text-white/60 dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.1),0_1px_2px_0_rgba(0,0,0,0.4)]";

/** The keyboard hints: the last row of the card, under a hairline – hidden on touch screens */
export function FilterMenuHints() {
  return (
    <div
      aria-hidden="true"
      class={cn(
        "flex h-8 items-center justify-between gap-3 border-t-[0.5px] px-3 text-xs leading-4 text-black/45 dark:text-white/45 pointer-coarse:hidden",
        HAIRLINE,
      )}
    >
      <span class="inline-flex items-center gap-0.5 whitespace-nowrap">
        <kbd class={KBD}>↑</kbd>
        <kbd class={KBD}>↓</kbd>
        <span class="ml-1">to navigate</span>
      </span>
      <span class="inline-flex items-center gap-0.5 whitespace-nowrap">
        <kbd class={KBD}>↵</kbd>
        <span class="ml-1">to select</span>
      </span>
    </div>
  );
}
