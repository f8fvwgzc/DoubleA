/*
 * Kbd – ported from affectUI "Kbd" (clean style).
 * Source: https://www.affectui.com/components/kbd
 *         https://github.com/flohoeller/affectui/blob/main/components/kbd-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { For, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type KbdPlatform = "mac" | "other";

export type KbdProps = JSX.HTMLAttributes<HTMLElement> & {
  /** One key or a combo, e.g. "esc" or ["mod", "K"]. `mod` is ⌘ on a Mac and Ctrl elsewhere. */
  keys?: string | readonly string[];
  /** sm: 16px high – in menus and hints · md: 20px high – in lists and help */
  size?: "sm" | "md";
  /** Draw the keys for a Mac (⌘ ⌥ ⇧) or for Windows and Linux – detected when left out */
  platform?: KbdPlatform;
};

type Named = { mac: string; other: string; spoken: [mac: string, other: string]; glyph?: boolean };
const NAMED: Record<string, Named> = {
  mod: { mac: "⌘", other: "Ctrl", spoken: ["Command", "Control"], glyph: true },
  cmd: { mac: "⌘", other: "⌘", spoken: ["Command", "Command"], glyph: true },
  ctrl: { mac: "⌃", other: "Ctrl", spoken: ["Control", "Control"], glyph: true },
  alt: { mac: "⌥", other: "Alt", spoken: ["Option", "Alt"], glyph: true },
  shift: { mac: "⇧", other: "Shift", spoken: ["Shift", "Shift"], glyph: true },
  enter: { mac: "↵", other: "Enter", spoken: ["Return", "Enter"], glyph: true },
  esc: { mac: "Esc", other: "Esc", spoken: ["Escape", "Escape"] },
  tab: { mac: "Tab", other: "Tab", spoken: ["Tab", "Tab"] },
  space: { mac: "Space", other: "Space", spoken: ["Space", "Space"] },
  backspace: { mac: "⌫", other: "Backspace", spoken: ["Delete", "Backspace"], glyph: true },
  delete: { mac: "⌦", other: "Del", spoken: ["Forward delete", "Delete"], glyph: true },
  up: { mac: "↑", other: "↑", spoken: ["Up arrow", "Up arrow"], glyph: true },
  down: { mac: "↓", other: "↓", spoken: ["Down arrow", "Down arrow"], glyph: true },
  left: { mac: "←", other: "←", spoken: ["Left arrow", "Left arrow"], glyph: true },
  right: { mac: "→", other: "→", spoken: ["Right arrow", "Right arrow"], glyph: true },
};
const ALIAS: Record<string, string> = {
  command: "cmd",
  meta: "cmd",
  "⌘": "cmd",
  control: "ctrl",
  option: "alt",
  opt: "alt",
  return: "enter",
  escape: "esc",
  del: "delete",
  arrowup: "up",
  arrowdown: "down",
  arrowleft: "left",
  arrowright: "right",
};
const SPOKEN: Record<string, string> = { ".": "Period", ",": "Comma", "/": "Slash", "?": "Question mark" };

const describe = (raw: string, os: KbdPlatform) => {
  const key = raw.trim();
  const named = NAMED[ALIAS[key.toLowerCase()] ?? key.toLowerCase()];
  if (named) {
    const mac = os === "mac";
    const label = mac ? named.mac : named.other;
    return { label, spoken: named.spoken[mac ? 0 : 1], glyph: !!named.glyph && label.length === 1 };
  }
  const label = key.length === 1 ? key.toUpperCase() : key;
  return { label, spoken: SPOKEN[key] ?? label, glyph: false };
};

const IS_MAC =
  typeof navigator !== "undefined" && /mac|iphone|ipad|ipod/i.test(navigator.platform || navigator.userAgent);

/** A key chip for shortcuts: one key (Esc) or a combo in one chip (⌘K); screen readers hear the keys spelled out */
export function Kbd(props: KbdProps) {
  const [l, rest] = splitProps(props, ["keys", "size", "platform", "class", "children"]);
  const os = (): KbdPlatform => l.platform ?? (IS_MAC ? "mac" : "other");
  const parts = () => {
    const list = l.keys == null ? [] : typeof l.keys === "string" ? [l.keys] : [...l.keys];
    return list.filter((k) => k.trim() !== "").map((k) => describe(k, os()));
  };
  return (
    <kbd
      class={cn(
        "relative inline-flex shrink-0 items-center justify-center bg-current/[0.07] align-middle leading-none font-medium tracking-[0.02em] whitespace-nowrap tabular-nums shadow-[inset_0_0_0_0.5px_color-mix(in_srgb,currentColor_6%,transparent)] select-none dark:bg-current/10",
        l.size === "md"
          ? "h-5 min-w-5 rounded-[5px] px-[5px] text-xs"
          : "h-4 min-w-4 rounded-[4px] px-1 text-[10.5px]",
        l.class,
      )}
      {...rest}
    >
      <Show when={parts().length} fallback={l.children}>
        <span
          aria-hidden="true"
          class={cn("inline-flex items-center [direction:ltr]", os() === "mac" ? "gap-px" : "gap-[3px]")}
        >
          <For each={parts()}>{(p) => <span class={cn(p.glyph && "text-[1.1em]")}>{p.label}</span>}</For>
        </span>
        <span class="sr-only">
          {parts()
            .map((p) => p.spoken)
            .join(" ")}
        </span>
      </Show>
    </kbd>
  );
}
