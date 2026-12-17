/*
 * TagInputChip – one chip of TagInput, ported from affectUI "Tag Input" (clean style).
 * Source: https://www.affectui.com/components/tag-input
 *         https://github.com/flohoeller/affectui/blob/main/components/tag-input-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Show } from "solid-js";
import { X } from "lucide-solid";
import { cn } from "~/lib/utils";
import { FOCUS } from "../tones";
import { Avatar } from "./Avatar";

export type TagInputChipProps = {
  tag: string;
  /** Marked by a first Backspace – the next one takes it out */
  armed?: boolean;
  /** Flashes blue: a value that was typed again */
  flash?: boolean;
  /** A small avatar with the initials, e.g. for people */
  avatar?: boolean;
  disabled?: boolean;
  onKeyDown: (e: KeyboardEvent) => void;
  onRemove: () => void;
};

const IDLE =
  "bg-black/[0.045] shadow-[inset_0_0_0_0.5px_rgba(0,0,0,0.06)] dark:bg-white/[0.07] dark:shadow-[inset_0_0_0_0.5px_rgba(255,255,255,0.08)]";
const ARMED = "bg-black/10 dark:bg-white/[0.14]";
const FLASH = "bg-[#0060e224] dark:bg-[#4d8dff47]";

/** A soft gray pill with the text and a small × */
export function TagInputChip(props: TagInputChipProps) {
  return (
    // Focus target for ← → Backspace and Delete (TagInput moves focus here); the × button is the pointer path
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions
    <span
      data-chip
      tabIndex={-1}
      title={props.tag}
      data-armed={props.armed || undefined}
      onKeyDown={(e) => props.onKeyDown(e)}
      class={cn(
        "inline-flex h-6 max-w-full animate-in items-center gap-[5px] rounded-[5px] pr-[3px] text-[12.5px] transition-colors duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] blur-in-[2px] fade-in zoom-in-[0.85] motion-reduce:animate-none pointer-coarse:h-[30px] pointer-coarse:text-sm",
        props.avatar ? "pl-[3px]" : "pl-2",
        props.flash ? FLASH : props.armed ? ARMED : IDLE,
        FOCUS,
      )}
    >
      <Show when={props.avatar}>
        <Avatar name={props.tag} size={20} class="pointer-events-none" />
      </Show>
      <span class="min-w-0 truncate">{props.tag}</span>
      <Show when={!props.disabled}>
        <button
          type="button"
          tabIndex={-1}
          aria-label={`Remove ${props.tag}`}
          // Keeps the caret in the field
          onPointerDown={(e) => e.preventDefault()}
          onClick={() => props.onRemove()}
          class="relative grid size-[18px] flex-none place-items-center rounded-[4px] text-black/45 transition-colors duration-150 before:absolute before:-inset-1 hover:bg-black/10 hover:text-black/90 dark:text-white/45 dark:hover:bg-white/[0.14] dark:hover:text-white/90 pointer-coarse:size-6"
        >
          <X class="size-2.5" strokeWidth={2} />
        </button>
      </Show>
    </span>
  );
}
