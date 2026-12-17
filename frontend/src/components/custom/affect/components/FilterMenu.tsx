/*
 * FilterMenu – ported from affectUI "Filter Menu" (clean style).
 * Source: https://www.affectui.com/components/filter-menu
 *         https://github.com/flohoeller/affectui/blob/main/components/filter-menu-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createMemo, createSignal, createUniqueId, For, Show } from "solid-js";
import { cn } from "~/lib/utils";
import { FOCUS, HAIRLINE, SURFACE } from "../tones";
import { FilterMenuChips, type FilterChip } from "./FilterMenuChips";
import { FilterMenuGroup, FilterMenuHints } from "./FilterMenuGroup";

export type FilterOption = {
  id: string;
  label: string;
  /** A colour dot in front of the label – a status's or a label's colour */
  color?: string;
};

export type FilterGroup = {
  id: string;
  label: string;
  options: FilterOption[];
  /** Put in front of the option on its chip, e.g. "Priority: " → "Priority: High" */
  chipPrefix?: string;
};

/** Picked option ids per group id */
export type FilterValue = Record<string, string[]>;

export type FilterMenuProps = {
  groups: FilterGroup[];
  /** Controlled value */
  value?: FilterValue;
  /** Starting value when uncontrolled */
  defaultValue?: FilterValue;
  onChange?: (value: FilterValue) => void;
  /** Groups that start open – by default the first one */
  defaultOpen?: string[];
  title?: string;
  /** Show the keyboard hints as the last row of the card */
  hints?: boolean;
  class?: string;
};

/**
 * Grouped filters: active ones on top as removable chips, below collapsible groups with their options as checkboxes.
 * ↑ ↓ Home End move through groups and options, Enter or Space picks, ← and → fold a group.
 */
export function FilterMenu(props: FilterMenuProps) {
  // Gaps, groups without an options list and options without a label are skipped; ids stay as given
  const groups = createMemo(() =>
    (Array.isArray(props.groups) ? props.groups : [])
      .filter((g): g is FilterGroup => !!g && typeof g === "object")
      .map((g) => ({
        ...g,
        label: String(g.label ?? ""),
        options: (Array.isArray(g.options) ? g.options : [])
          .filter((o): o is FilterOption => !!o && typeof o === "object")
          .map((o) => ({ ...o, label: String(o.label ?? "") })),
      })),
  );
  const uid = createUniqueId();
  const [inner, setInner] = createSignal<FilterValue>(props.defaultValue ?? {});
  const picked = () => props.value ?? inner();
  const firstOpen = groups()
    .slice(0, 1)
    .map((g) => g.id);
  const [open, setOpen] = createSignal<ReadonlySet<string>>(new Set(props.defaultOpen ?? firstOpen));
  const [focus, setFocus] = createSignal<string | null>(null);
  let list!: HTMLDivElement;

  const commit = (next: FilterValue) => {
    if (props.value === undefined) setInner(next);
    props.onChange?.(next);
  };
  // Only lists count – a string or a stray value in `value` picks nothing
  const pickedIn = (g: string) => {
    const v = picked()[g];
    return Array.isArray(v) ? v : [];
  };
  const isOn = (g: string, o: string) => pickedIn(g).includes(o);
  const toggle = (g: string, o: string) => {
    const cur = pickedIn(g);
    commit({ ...picked(), [g]: cur.includes(o) ? cur.filter((x) => x !== o) : [...cur, o] });
  };
  const toggleGroup = (g: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (next.has(g)) next.delete(g);
      else next.add(g);
      return next;
    });

  // Chips in the order of the groups and their options – one per picked id, even if an id repeats
  const chips = createMemo<FilterChip[]>(() => {
    const seen = new Set<string>();
    const once = (key: string) => !seen.has(key) && !!seen.add(key);
    return groups().flatMap((g) =>
      g.options
        .filter((o) => isOn(g.id, o.id) && once(`${g.id}\u0000${o.id}`))
        .map((o) => ({ group: g, option: o, label: `${g.chipPrefix ?? ""}${o.label}` })),
    );
  });

  // Everything the arrow keys can reach, top to bottom: "g:<group>" and "o:<group>:<option>", from positions
  const rows = createMemo(() =>
    groups().flatMap((g, gi) => [
      `g:${gi}`,
      ...(open().has(g.id) ? g.options.map((_, oi) => `o:${gi}:${oi}`) : []),
    ]),
  );
  const moveTo = (key: string) => {
    setFocus(key);
    list.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`)?.focus();
  };

  const onKeyDown = (e: KeyboardEvent) => {
    const all = rows();
    const i = all.indexOf(focus() ?? "");
    const [kind, gi, oi] = i >= 0 ? all[i].split(":") : [];
    const group = gi === undefined ? undefined : groups()[+gi];
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      moveTo(all[Math.max(0, Math.min(all.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))] ?? all[0]);
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      moveTo(all[e.key === "Home" ? 0 : all.length - 1]);
    } else if (group && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
      e.preventDefault();
      if (e.key === "ArrowRight" && !open().has(group.id)) toggleGroup(group.id);
      if (e.key === "ArrowLeft") {
        if (open().has(group.id)) toggleGroup(group.id);
        moveTo(`g:${gi}`);
      }
    } else if (group && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      if (kind === "o") toggle(group.id, group.options[+oi].id);
      else toggleGroup(group.id);
    }
  };

  return (
    <div class={cn("w-full max-w-[400px] overflow-hidden text-[13px] leading-5", SURFACE, props.class)}>
      <div class="flex items-center justify-between gap-3 pt-3 pr-2.5 pb-2 pl-4">
        <span
          class="min-w-0 truncate text-start text-[15px] leading-6 font-medium"
          dir="auto"
          title={props.title}
        >
          {props.title ?? "Filters"}
        </span>
        <button
          type="button"
          disabled={chips().length === 0}
          onClick={() => commit({})}
          class={cn(
            "h-7 flex-none rounded-[6px] px-2 font-medium text-black/60 transition-colors duration-150 enabled:hover:bg-black/[0.03] enabled:hover:text-foreground disabled:cursor-default disabled:text-black/30 dark:text-white/60 dark:enabled:hover:bg-white/[0.04] dark:disabled:text-white/30 pointer-coarse:h-9",
            FOCUS,
          )}
        >
          Clear all
        </button>
      </div>

      <FilterMenuChips chips={chips()} onRemove={(c) => toggle(c.group.id, c.option.id)} />

      {/* Arrow keys from the focused row buttons inside bubble up to here */}
      {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions */}
      <div
        ref={(el) => (list = el)}
        onKeyDown={onKeyDown}
        class={cn("grid grid-cols-[minmax(0,1fr)] border-t-[0.5px] p-1", HAIRLINE)}
      >
        <For each={groups()}>
          {(g, gi) => (
            <FilterMenuGroup
              group={g}
              index={gi()}
              uid={uid}
              open={open().has(g.id)}
              focus={focus()}
              isOn={(o) => isOn(g.id, o)}
              onToggle={(o) => toggle(g.id, o)}
              onToggleGroup={() => toggleGroup(g.id)}
              onFocusRow={(k) => setFocus(k)}
            />
          )}
        </For>
      </div>

      <Show when={props.hints ?? true}>
        <FilterMenuHints />
      </Show>
    </div>
  );
}
