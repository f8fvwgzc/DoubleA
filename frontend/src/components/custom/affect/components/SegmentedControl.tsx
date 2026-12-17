/*
 * SegmentedControl – ported from affectUI "Segmented Control" (clean style).
 * Source: https://www.affectui.com/components/segmented-control
 *         https://github.com/flohoeller/affectui/blob/main/components/segmented-control-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { SegmentedControl as KSegmented } from "@kobalte/core/segmented-control";
import { Tabs } from "@kobalte/core/tabs";
import { createMemo, createSignal, For, Match, splitProps, Switch } from "solid-js";
import { cn } from "~/lib/utils";
import {
  indicatorClass,
  optionClass,
  padClass,
  SEG_SIZE,
  SegmentContent,
  trackClass,
  type SegmentOption,
  type SegmentSize,
  type SegmentVariant,
} from "./SegmentedControlParts";

export type { SegmentOption } from "./SegmentedControlParts";

export type SegmentedControlProps<T extends string = string> = {
  options: SegmentOption<T>[];
  /** Controlled value */
  value?: T;
  /** Starting value when uncontrolled – defaults to the first enabled option */
  defaultValue?: T;
  onChange?: (value: T) => void;
  size?: SegmentSize;
  /** buttons: separate chips, the active one filled · tray: light track with a raised pill · underline: text tabs with a sliding line */
  variant?: SegmentVariant;
  /** Fill the container with equal segments */
  fullWidth?: boolean;
  /** radio: a radiogroup (default) · tabs: a tablist that switches panels */
  kind?: "radio" | "tabs";
  disabled?: boolean;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  class?: string;
};

/** Switch between two to six options. Arrow keys, Home and End move and select (Kobalte); scrolls sideways when tight */
export function SegmentedControl<T extends string = string>(props: SegmentedControlProps<T>) {
  const [l] = splitProps(props, [
    "options",
    "value",
    "defaultValue",
    "onChange",
    "size",
    "variant",
    "fullWidth",
    "kind",
    "disabled",
    "aria-label",
    "aria-labelledby",
    "class",
  ]);
  // Gaps and repeated values are dropped – one value, one option
  const options = createMemo(() => {
    const seen = new Set<string>();
    return (Array.isArray(l.options) ? l.options : []).filter((o) => {
      if (!o || o.value == null || seen.has(String(o.value))) return false;
      seen.add(String(o.value));
      return true;
    });
  });
  // Unknown sizes and variants fall back to the defaults
  const size = (): SegmentSize => (l.size === "sm" || l.size === "lg" ? l.size : "md");
  const variant = (): SegmentVariant =>
    l.variant === "tray" || l.variant === "underline" ? l.variant : "buttons";
  const full = () => !!l.fullWidth;

  const [inner, setInner] = createSignal<T | undefined>(
    props.defaultValue ?? options().find((o) => !o.disabled)?.value,
  );
  const current = () => (l.value !== undefined ? l.value : inner());
  const select = (v: string) => {
    const opt = options().find((o) => o.value === v);
    if (!opt || opt.disabled || l.disabled || v === current()) return;
    if (l.value === undefined) setInner(() => opt.value);
    l.onChange?.(opt.value);
  };
  const active = (o: SegmentOption<T>) => (o.value === current() ? "" : undefined);

  return (
    <div
      class={cn(
        "group/seg inline-flex max-w-full min-w-0 overflow-x-auto align-middle font-medium antialiased",
        "[scrollbar-width:none] overscroll-x-contain [&::-webkit-scrollbar]:hidden",
        SEG_SIZE[size()].text,
        full() && "flex w-full",
        l.disabled && "pointer-events-none opacity-50",
        l.class,
      )}
    >
      <Switch>
        <Match when={l.kind === "tabs"}>
          <Tabs value={current()} onChange={select} disabled={l.disabled} class="contents">
            <Tabs.List
              aria-label={l["aria-label"]}
              aria-labelledby={l["aria-labelledby"]}
              class={trackClass(variant(), size(), full())}
            >
              <Tabs.Indicator class={indicatorClass(variant(), true)} />
              <For each={options()}>
                {(o) => (
                  <Tabs.Trigger
                    value={o.value}
                    disabled={o.disabled}
                    aria-label={o.ariaLabel}
                    aria-controls={o.controls}
                    data-active={active(o)}
                    class={cn(
                      optionClass(variant(), size()),
                      padClass(variant(), size(), full()),
                      "outline-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[#0060e2b3]",
                    )}
                  >
                    <SegmentContent option={o} size={size()} />
                  </Tabs.Trigger>
                )}
              </For>
            </Tabs.List>
          </Tabs>
        </Match>
        <Match when={l.kind !== "tabs"}>
          <KSegmented
            value={current() ?? ""}
            onChange={select}
            disabled={l.disabled}
            aria-label={l["aria-label"]}
            aria-labelledby={l["aria-labelledby"]}
            class={trackClass(variant(), size(), full())}
          >
            <KSegmented.Indicator class={indicatorClass(variant(), false)} />
            <For each={options()}>
              {(o) => (
                <KSegmented.Item
                  value={o.value}
                  disabled={o.disabled}
                  data-active={active(o)}
                  class={cn(
                    optionClass(variant(), size()),
                    "has-[:focus-visible]:outline-2 has-[:focus-visible]:-outline-offset-2 has-[:focus-visible]:outline-[#0060e2b3]",
                  )}
                >
                  <KSegmented.ItemInput aria-label={o.ariaLabel} />
                  <KSegmented.ItemLabel
                    class={cn(
                      "flex size-full cursor-[inherit] items-center justify-center",
                      padClass(variant(), size(), full()),
                    )}
                  >
                    <SegmentContent option={o} size={size()} />
                  </KSegmented.ItemLabel>
                </KSegmented.Item>
              )}
            </For>
          </KSegmented>
        </Match>
      </Switch>
    </div>
  );
}
