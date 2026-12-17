/*
 * Kbd – ported from affectUI "Kbd" (clean style).
 * Source: https://www.affectui.com/components/kbd
 *         https://github.com/flohoeller/affectui/blob/main/components/kbd-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ./LICENSE.
 * React port of DoubleA's SolidJS port (frontend/src/components/custom/affect/components/Kbd.tsx).
 */
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';

const GLYPH: Record<string, string> = {
  mod: '⌘',
  cmd: '⌘',
  ctrl: '⌃',
  alt: '⌥',
  shift: '⇧',
  enter: '↵',
  up: '↑',
  down: '↓',
  left: '←',
  right: '→',
  backspace: '⌫',
};

/** A key chip: <Kbd keys={['mod', 'K']} /> or <Kbd>Esc</Kbd>. `mod` is drawn as ⌘. */
export function Kbd({
  keys,
  children,
  size = 'md',
}: {
  keys?: string | string[];
  children?: ReactNode;
  size?: 'sm' | 'md';
}) {
  const list = keys == null ? [] : typeof keys === 'string' ? [keys] : keys;
  return (
    <kbd
      className={cn(
        'not-prose relative inline-flex shrink-0 items-center justify-center gap-px bg-current/[0.07] align-middle font-sans leading-none font-medium tracking-[0.02em] whitespace-nowrap tabular-nums shadow-[inset_0_0_0_0.5px_color-mix(in_srgb,currentColor_6%,transparent)] select-none dark:bg-current/10',
        size === 'md'
          ? 'h-5 min-w-5 rounded-[5px] px-[5px] text-xs'
          : 'h-4 min-w-4 rounded-[4px] px-1 text-[10.5px]',
      )}
    >
      {list.length
        ? list.map((k) => (
            <span key={k}>{GLYPH[k.toLowerCase()] ?? (k.length === 1 ? k.toUpperCase() : k)}</span>
          ))
        : children}
    </kbd>
  );
}
