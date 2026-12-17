/*
 * Shared look for the affectUI ports: six soft tones and the "clean" card / popover surfaces.
 * Colors taken from affectUI's clean style – https://www.affectui.com/design-system/colors
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ./LICENSE.
 */

export type Tone = "neutral" | "info" | "success" | "warning" | "danger" | "purple";

export const TONES: Tone[] = ["neutral", "info", "success", "warning", "danger", "purple"];

/** soft: tinted background · fg: text in the tone · dot: a solid mark in the tone · ring: a soft outline */
export const TONE: Record<Tone, { soft: string; fg: string; dot: string; solid: string }> = {
  neutral: {
    soft: "bg-black/[0.06] dark:bg-white/[0.08]",
    fg: "text-black/60 dark:text-white/60",
    dot: "bg-black/30 dark:bg-white/35",
    solid: "bg-neutral-500",
  },
  info: {
    soft: "bg-[#008ff519] dark:bg-[#0077ff3a]",
    fg: "text-[#006dcbf2] dark:text-[#70b8ff]",
    dot: "bg-[#006dcbf2] dark:bg-[#70b8ff]",
    solid: "bg-[#0a84ff]",
  },
  success: {
    soft: "bg-[#00a43319] dark:bg-[#00f04a1f]",
    fg: "text-[#007d2ee0] dark:text-[#5fc88a]",
    dot: "bg-[#007d2ee0] dark:bg-[#5fc88a]",
    solid: "bg-[#1f9d55]",
  },
  warning: {
    soft: "bg-[#ff9c0029] dark:bg-[#fb6a0025]",
    fg: "text-[#b25e00] dark:text-[#ffb35c]",
    dot: "bg-[#b25e00] dark:bg-[#ffb35c]",
    solid: "bg-[#f59e0b]",
  },
  danger: {
    soft: "bg-[#f52b0018] dark:bg-[#ff35232b]",
    fg: "text-[#d72400da] dark:text-[#ff8a7a]",
    dot: "bg-[#d72400da] dark:bg-[#ff8a7a]",
    solid: "bg-[#e5484d]",
  },
  purple: {
    soft: "bg-[#a651f01c] dark:bg-[#b98af029]",
    fg: "text-[#8a35d6] dark:text-[#c9a2f5]",
    dot: "bg-[#8a35d6] dark:bg-[#c9a2f5]",
    solid: "bg-[#a651f0]",
  },
};

export const toneOf = (t: string | undefined): Tone => (TONES.includes(t as Tone) ? (t as Tone) : "neutral");

/** The clean card: a 0.5px hairline and a soft drop instead of a border */
export const SURFACE =
  "rounded-[10px] bg-card text-card-foreground shadow-[0_0_0_0.5px_rgba(0,0,0,0.06),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.1),0_1px_2px_rgba(0,0,0,0.4)]";

/** Lifted on hover (interactive cards) */
export const SURFACE_HOVER =
  "hover:shadow-[0_0_0_0.5px_rgba(0,0,0,0.1),0_2px_6px_-1px_rgba(0,0,0,0.08),0_1px_2px_0_rgba(0,0,0,0.05)] dark:hover:shadow-[0_0_0_0.5px_rgba(255,255,255,0.16),0_2px_6px_rgba(0,0,0,0.4)]";

/** Menus and popovers */
export const POPOVER =
  "rounded-[10px] bg-popover text-popover-foreground shadow-[0_0_0_0.5px_rgba(0,0,0,0.1),0_12px_32px_-8px_rgba(0,0,0,0.16)] dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.14),0_12px_32px_-8px_rgba(0,0,0,0.6)]";

/** A 0.5px hairline between rows */
export const HAIRLINE = "border-black/[0.08] dark:border-white/10";

/** Focus ring used by every ported control */
export const FOCUS =
  "outline-none focus-visible:ring-2 focus-visible:ring-[#0060e2b3] focus-visible:ring-offset-1";

/** Quiet secondary text */
export const MUTED = "text-black/60 dark:text-white/60";
