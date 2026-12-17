/*
 * Avatar – ported from affectUI "Avatar" (clean style).
 * Source: https://www.affectui.com/components/avatar
 *         https://github.com/flohoeller/affectui/blob/main/components/avatar-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA. The agent pixel mark is not ported (no agentic UI here).
 */
import { createSignal, For, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type AvatarSize = 20 | 24 | 32 | 40;
export type AvatarStatus = "online" | "away" | "busy";

export type AvatarProps = Omit<JSX.HTMLAttributes<HTMLSpanElement>, "children"> & {
  /** Who it is – the initials, the accessible name and the color come from it */
  name?: string;
  /** The picture; while it loads, and when it fails, the initials show instead */
  src?: string;
  size?: AvatarSize;
  /** circle: people · square: workspaces and teams */
  shape?: "circle" | "square";
  /** A dot on the corner, also read out after the name */
  status?: AvatarStatus;
  /** What the color is made from, e.g. a user id – the name when left out */
  seed?: string;
};

const SIZE: Record<AvatarSize, { box: string; text: string; dot: string; sq: string }> = {
  20: { box: "size-5", text: "text-[8.5px]", dot: "size-1.5", sq: "rounded-[5px]" },
  24: { box: "size-6", text: "text-[10px]", dot: "size-[7px]", sq: "rounded-[6px]" },
  32: { box: "size-8", text: "text-xs", dot: "size-[9px]", sq: "rounded-lg" },
  40: { box: "size-10", text: "text-sm", dot: "size-2.5", sq: "rounded-[10px]" },
};
const sizeOf = (s?: number): AvatarSize => (s === 20 || s === 24 || s === 40 ? s : 32);

const STATUS_BG: Record<AvatarStatus, string> = {
  online: "bg-[#5fc88a] dark:bg-[#7dcf9f]",
  away: "bg-[#e8b000] dark:bg-[#e6c24d]",
  busy: "bg-[#f04438] dark:bg-[#ff6b5f]",
};

/** One of eight soft hues, always the same for the same name or id */
const HUES = [214, 152, 40, 22, 330, 268, 174, 196];
export const hueOf = (key: string) => {
  let h = 7;
  for (const c of key) h = (h * 31 + c.codePointAt(0)!) >>> 0;
  return HUES[h % 8];
};

const LETTER = /[\p{L}\p{N}]/u;
const SUFFIX = /^(jr|sr|ii|iii|iv|vi|phd|md|esq)\.?$/i;
/** "Mara Lindqvist" → ML, "Cher" → C, "(Ana) Ruiz" → AR, "Chris Montgomery III" → CM */
export function initialsOf(name: string) {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const firsts = words
    .filter((w, i, all) => !(i > 0 && i === all.length - 1 && SUFFIX.test(w)))
    .map((w) => Array.from(w).find((g) => LETTER.test(g)))
    .filter((g): g is string => !!g);
  if (!firsts.length) return Array.from(words[0] ?? "")[0] ?? "";
  return (firsts.length > 1 ? firsts[0] + firsts[firsts.length - 1] : firsts[0]).toLocaleUpperCase();
}

/** A person's picture, falling back to their initials on a soft color of their own, with an optional status dot */
export function Avatar(props: AvatarProps) {
  const [l, rest] = splitProps(props, ["name", "src", "size", "shape", "status", "seed", "class", "style"]);
  const [loaded, setLoaded] = createSignal<string | null>(null);
  const [failed, setFailed] = createSignal<string | null>(null);
  const s = () => SIZE[sizeOf(l.size)];
  const key = () => (l.seed ?? l.name ?? "").trim();
  const who = () => l.name?.trim();
  const label = () => (who() ? (l.status ? `${who()}, ${l.status}` : who()) : undefined);
  const showImg = () => !!l.src && failed() !== l.src;
  const ready = () => showImg() && loaded() === l.src;
  const round = () => (l.shape === "square" ? s().sq : "rounded-full");

  return (
    <span
      role={label() ? "img" : undefined}
      aria-label={label()}
      aria-hidden={label() ? undefined : true}
      class={cn("relative inline-grid shrink-0 align-middle antialiased select-none", s().box, l.class)}
      style={key() ? { "--h": String(hueOf(key())) } : undefined}
      {...rest}
    >
      <span
        class={cn(
          "relative grid size-full place-items-center overflow-hidden",
          round(),
          key()
            ? "bg-[hsl(var(--h)_70%_93%)] text-[hsl(var(--h)_48%_36%)] dark:bg-[hsl(var(--h)_28%_24%)] dark:text-[hsl(var(--h)_60%_80%)]"
            : "bg-black/[0.06] text-black/60 dark:bg-white/[0.08] dark:text-white/60",
        )}
      >
        <span
          dir="auto"
          aria-hidden="true"
          class={cn("leading-none font-medium [grid-area:1/1]", s().text, ready() && "invisible")}
        >
          {initialsOf(l.name ?? "")}
        </span>
        <Show when={showImg()}>
          <img
            src={l.src}
            alt=""
            loading="lazy"
            decoding="async"
            draggable={false}
            class={cn(
              "block size-full object-cover opacity-0 transition-opacity duration-200 [grid-area:1/1]",
              ready() && "opacity-100",
            )}
            onLoad={() => setLoaded(l.src ?? null)}
            onError={() => setFailed(l.src ?? null)}
          />
        </Show>
      </span>
      <Show when={l.status}>
        {(st) => (
          <span
            aria-hidden="true"
            class={cn(
              "absolute end-0 bottom-0 rounded-full shadow-[0_0_0_1.5px_var(--color-background)]",
              s().dot,
              STATUS_BG[st()],
              l.shape === "square" && "-end-0.5 -bottom-0.5",
            )}
          />
        )}
      </Show>
    </span>
  );
}

export type AvatarGroupProps = {
  people: { name: string; src?: string; status?: AvatarStatus }[];
  /** How many show before the rest becomes +N */
  max?: number;
  size?: AvatarSize;
  /** How many there are in all, when you pass only the first few */
  total?: number;
  shape?: "circle" | "square";
  class?: string;
};

/** Avatars that overlap by a quarter, each cut out of the one before by a ring, ending in +N */
export function AvatarGroup(props: AvatarGroupProps) {
  const size = () => sizeOf(props.size);
  const limit = () => Math.max(1, Math.floor(props.max ?? 4));
  const shown = () => props.people.slice(0, limit());
  const more = () => Math.max(props.people.length, props.total ?? 0) - shown().length;
  const overlap = () => ({ 20: "-ms-[5px]", 24: "-ms-1.5", 32: "-ms-2", 40: "-ms-2.5" })[size()];
  return (
    <div class={cn("isolate inline-flex items-center align-middle", props.class)}>
      <For each={shown()}>
        {(p, i) => (
          <Avatar
            name={p.name}
            src={p.src}
            status={p.status}
            size={size()}
            shape={props.shape}
            class={cn(
              "[&>span:first-child]:ring-2 [&>span:first-child]:ring-background",
              i() > 0 && overlap(),
            )}
          />
        )}
      </For>
      <Show when={more() > 0}>
        <span
          class={cn(
            "inline-grid place-items-center bg-muted px-1 leading-none font-medium text-muted-foreground tabular-nums ring-2 ring-background",
            SIZE[size()].text,
            props.shape === "square" ? SIZE[size()].sq : "rounded-full",
            overlap(),
          )}
          style={{ height: `${size()}px`, "min-width": `${size()}px` }}
        >
          <span aria-hidden="true">{more() > 99 ? "99+" : `+${more()}`}</span>
          <span class="sr-only">{new Intl.NumberFormat().format(more())} more</span>
        </span>
      </Show>
    </div>
  );
}
