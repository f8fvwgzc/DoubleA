/*
 * Switch – ported from affectUI "Switch" (clean style).
 * Source: https://www.affectui.com/components/switch
 *         https://github.com/flohoeller/affectui/blob/main/components/switch-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createUniqueId, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type SwitchProps = Omit<JSX.InputHTMLAttributes<HTMLInputElement>, "type" | "size" | "role"> & {
  /** Shown next to the switch; clicking it toggles */
  label?: JSX.Element;
  /** A quiet second line under the label */
  description?: JSX.Element;
  /** start: the switch before the text · end: after it, across the row – the settings look */
  placement?: "start" | "end";
  /** sm 16 · md 20 high */
  size?: "sm" | "md";
};

/** On or off for something that takes effect right away: a real checkbox with role="switch" */
export function Switch(props: SwitchProps) {
  const [l, rest] = splitProps(props, [
    "label",
    "description",
    "placement",
    "size",
    "class",
    "id",
    "disabled",
  ]);
  const auto = createUniqueId();
  const inputId = () => l.id ?? `${auto}-input`;
  const descId = `${auto}-desc`;
  const sm = () => l.size === "sm";
  return (
    <div class={cn("min-w-0 text-[13px] leading-5", l.class)}>
      <label
        for={inputId()}
        class={cn(
          "flex min-w-0 cursor-pointer items-start gap-2.5 [-webkit-tap-highlight-color:transparent]",
          l.placement === "end" && "flex-row-reverse justify-between gap-4",
          l.disabled && "cursor-not-allowed opacity-50",
        )}
      >
        <span class="relative grid h-5 shrink-0 place-items-center">
          <input
            {...rest}
            id={inputId()}
            type="checkbox"
            // The native checkbox carries the checked state, so aria-checked is not needed
            // oxlint-disable-next-line jsx-a11y/role-has-required-aria-props
            role="switch"
            disabled={l.disabled}
            aria-describedby={l.description != null ? descId : undefined}
            class="peer absolute -inset-1.5 m-0 size-[calc(100%+12px)] cursor-[inherit] opacity-0"
          />
          <span
            aria-hidden="true"
            class={cn(
              "pointer-events-none relative block rounded-full bg-black/12 transition-colors duration-200 motion-reduce:transition-none",
              "peer-checked:bg-black/88 peer-hover:peer-enabled:bg-black/18 peer-hover:peer-enabled:peer-checked:bg-black/78",
              "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-[#0060e2b3]",
              "dark:bg-white/16 dark:peer-checked:bg-white/90 dark:peer-checked:*:bg-[#161618] dark:peer-checked:*:shadow-none",
              sm()
                ? "h-4 w-[26px] peer-checked:*:translate-x-2.5 peer-active:peer-enabled:*:w-[17px] peer-active:peer-enabled:peer-checked:*:translate-x-[5px]"
                : "h-5 w-8 peer-checked:*:translate-x-3 peer-active:peer-enabled:*:w-[21px] peer-active:peer-enabled:peer-checked:*:translate-x-[7px]",
            )}
          >
            <span
              class={cn(
                "absolute top-0.5 left-0.5 rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.18),0_0_0_0.5px_rgba(0,0,0,0.04)]",
                "transition-[translate,width] duration-[260ms,160ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none",
                sm() ? "h-3 w-3" : "h-4 w-4",
              )}
            />
          </span>
        </span>
        <Show when={l.label != null || l.description != null}>
          <span class="grid min-w-0 flex-1">
            <Show when={l.label != null}>
              <span class="[overflow-wrap:anywhere]">{l.label}</span>
            </Show>
            <Show when={l.description != null}>
              <span id={descId} class="text-xs [overflow-wrap:anywhere] text-black/45 dark:text-white/45">
                {l.description}
              </span>
            </Show>
          </span>
        </Show>
      </label>
    </div>
  );
}
