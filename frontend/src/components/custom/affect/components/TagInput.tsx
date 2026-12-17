/*
 * TagInput – ported from affectUI "Tag Input" (clean style).
 * Source: https://www.affectui.com/components/tag-input
 *         https://github.com/flohoeller/affectui/blob/main/components/tag-input-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createUniqueId, For, Show, type JSX } from "solid-js";
import { cn } from "~/lib/utils";
import { TagInputChip } from "./TagInputChip";
import { createTagInput } from "./TagInputLogic";

export type TagInputProps = {
  /** The chips – makes it controlled */
  value?: string[];
  defaultValue?: string[];
  onChange?: (tags: string[]) => void;
  /** Shown above the field and tied to it */
  label?: JSX.Element;
  /** A quiet line under the field – a message takes its place while there is one */
  hint?: JSX.Element;
  /** Marks the field invalid and shows this under it */
  error?: JSX.Element;
  /** "Optional" next to the label */
  optional?: boolean;
  placeholder?: string;
  /** Checks a value before it becomes a chip: true to accept, or a message that says what's wrong */
  validate?: (tag: string) => true | string;
  /** Cleans a value before it's checked, e.g. lowercases a label (default: trim) */
  normalize?: (tag: string) => string;
  /** Also split on spaces – right for emails and single words, wrong for names with spaces */
  splitOnSpace?: boolean;
  /** At most this many chips */
  max?: number;
  /** A small avatar on every chip, e.g. for people */
  avatar?: boolean;
  disabled?: boolean;
  /** Sends the chips with a form, as one hidden input per chip */
  name?: string;
  id?: string;
  class?: string;
  "aria-label"?: string;
  ref?: HTMLInputElement | ((el: HTMLInputElement) => void);
};

/** The box has the text field's look; chips wrap onto new lines and it grows with them */
const BOX =
  "flex max-h-[156px] min-h-8 min-w-0 cursor-text flex-wrap items-center gap-1 overflow-y-auto overscroll-contain rounded-[7px] bg-background px-1 py-[3px] [scrollbar-width:thin] transition-shadow duration-150 pointer-coarse:min-h-10";
const BOX_OK =
  "shadow-[0_0_0_0.5px_rgba(0,0,0,0.08),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] hover:not-focus-within:shadow-[0_0_0_0.5px_rgba(0,0,0,0.13),0_1px_1px_-1px_rgba(0,0,0,0.12),0_1px_2px_0_rgba(0,0,0,0.06)] focus-within:shadow-[0_0_0_1px_rgba(0,0,0,0.28),0_1px_2px_0_rgba(0,0,0,0.06)] dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.14),0_1px_2px_0_rgba(0,0,0,0.4)] dark:hover:not-focus-within:shadow-[0_0_0_0.5px_rgba(255,255,255,0.2),0_1px_2px_0_rgba(0,0,0,0.4)] dark:focus-within:shadow-[0_0_0_1px_rgba(255,255,255,0.3),0_1px_2px_0_rgba(0,0,0,0.4)]";
const BOX_INVALID =
  "shadow-[0_0_0_1px_rgba(240,68,56,0.55),0_1px_2px_0_rgba(0,0,0,0.05)] dark:shadow-[0_0_0_1px_rgba(255,107,95,0.5),0_1px_2px_0_rgba(0,0,0,0.4)]";

/**
 * Several values in one field, as chips: Enter, comma or Tab adds what you typed, a pasted list becomes many chips,
 * a value that fails the check stays in the field with a message, and a duplicate flashes the chip it repeats.
 * Backspace on an empty field marks the last chip, a second one takes it out; ← and → walk the chips.
 */
export function TagInput(props: TagInputProps) {
  const uid = createUniqueId();
  const inputId = () => props.id ?? `${uid}-input`;
  let input!: HTMLInputElement;
  let box!: HTMLDivElement;
  const s = createTagInput(props, { input: () => input, box: () => box });

  return (
    <div
      class={cn(
        "flex min-w-0 flex-col gap-1.5 text-[13px] leading-5",
        props.disabled && "opacity-55",
        props.class,
      )}
    >
      <Show when={props.label != null}>
        <div class="flex min-w-0 items-baseline gap-1.5">
          <label for={inputId()} class="min-w-0 cursor-default font-medium [overflow-wrap:anywhere]">
            {props.label}
          </label>
          <Show when={props.optional}>
            <span class="flex-none text-xs leading-4 text-black/45 dark:text-white/45">Optional</span>
          </Show>
        </div>
      </Show>
      {/* A click on the box's empty space puts the caret in the field */}
      <div
        ref={(el) => (box = el)}
        onPointerDown={(e) => {
          if (e.target !== e.currentTarget) return;
          e.preventDefault();
          input.focus();
        }}
        class={cn(BOX, s.invalid() ? BOX_INVALID : BOX_OK, props.disabled && "cursor-not-allowed")}
      >
        <For each={s.tags()}>
          {(tag, i) => (
            <TagInputChip
              tag={tag}
              armed={s.armed() && i() === s.tags().length - 1}
              flash={s.flash() === tag}
              avatar={props.avatar}
              disabled={props.disabled}
              onKeyDown={(e) => s.onChipKey(e, i())}
              onRemove={() => s.remove(tag)}
            />
          )}
        </For>
        <input
          ref={(el) => {
            input = el;
            if (typeof props.ref === "function") props.ref(el);
          }}
          id={inputId()}
          value={s.draft()}
          placeholder={s.full() ? "" : s.tags().length ? "Add more…" : (props.placeholder ?? "Add…")}
          disabled={props.disabled || s.full()}
          dir="auto"
          autocomplete="off"
          spellcheck={false}
          aria-label={props["aria-label"]}
          aria-invalid={s.invalid() || undefined}
          aria-describedby={[s.message() ? `${uid}-message` : null, `${uid}-live`].filter(Boolean).join(" ")}
          onInput={s.onInput}
          onKeyDown={s.onKeyDown}
          onPaste={s.onPaste}
          onBlur={s.onBlur}
          class="h-6 min-w-20 flex-[1_0_80px] bg-transparent px-1.5 outline-none placeholder:text-black/30 disabled:cursor-not-allowed dark:placeholder:text-white/30 pointer-coarse:h-[30px] pointer-coarse:text-base"
        />
      </div>
      <Show when={props.name}>
        {(name) => <For each={s.tags()}>{(tag) => <input type="hidden" name={name()} value={tag} />}</For>}
      </Show>
      <Show when={s.message() || props.max != null}>
        <div class="flex min-w-0 items-start gap-3">
          {/* Keyed on its kind, so a message coming in or going back to the hint fades in */}
          <Show when={s.shownError() ? "error" : s.message() ? "hint" : null} keyed>
            {(kind) => (
              <p
                id={`${uid}-message`}
                aria-live={kind === "error" ? "polite" : undefined}
                class={cn(
                  "min-w-0 flex-1 animate-in text-xs leading-4 [overflow-wrap:anywhere] duration-[260ms] blur-in-[2px] fade-in slide-in-from-top-[3px] motion-reduce:animate-none",
                  s.invalid() ? "text-[#c4320a] dark:text-[#ff8a7a]" : "text-black/45 dark:text-white/45",
                )}
              >
                {s.message()}
              </p>
            )}
          </Show>
          <Show when={props.max != null}>
            <span
              class={cn(
                "ml-auto flex-none text-xs leading-4 tabular-nums",
                s.full() ? "text-black/60 dark:text-white/60" : "text-black/30 dark:text-white/30",
              )}
            >
              {s.tags().length}/{props.max}
            </span>
          </Show>
        </div>
      </Show>
      <output id={`${uid}-live`} class="sr-only">
        {s.said()}
      </output>
    </div>
  );
}
