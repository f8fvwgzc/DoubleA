/*
 * Checkbox – ported from affectUI "Checkbox" (clean style).
 * Source: https://www.affectui.com/components/checkbox
 *         https://github.com/flohoeller/affectui/blob/main/components/checkbox-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createUniqueId, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

export type CheckboxProps = Omit<JSX.InputHTMLAttributes<HTMLInputElement>, "type" | "size"> & {
  /** Shown next to the box; clicking it toggles */
  label?: JSX.Element;
  /** A quiet second line under the label */
  description?: JSX.Element;
  /** "Some of them" – a dash instead of the check, e.g. for Select all */
  indeterminate?: boolean;
  /** Marks it invalid and shows this under it */
  error?: JSX.Element;
  /** plain: the box and its text · card: a row that is clickable as a whole and lights up when checked */
  variant?: "plain" | "card";
};

const shows = (v: unknown) => v != null && typeof v !== "boolean" && v !== "";

/** A real checkbox with a label and a quiet second line; the box fills and its check draws itself */
export function Checkbox(props: CheckboxProps) {
  const [l, rest] = splitProps(props, [
    "label",
    "description",
    "indeterminate",
    "error",
    "variant",
    "class",
    "id",
    "disabled",
    "ref",
  ]);
  const auto = createUniqueId();
  const inputId = () => l.id ?? `${auto}-input`;
  const card = () => l.variant === "card";
  const describedBy = () =>
    [l.description != null ? `${auto}-desc` : null, shows(l.error) ? `${auto}-error` : null]
      .filter(Boolean)
      .join(" ") || undefined;
  return (
    <div class={cn("flex min-w-0 flex-col gap-1 text-[13px] leading-5", l.class)}>
      <label
        for={inputId()}
        class={cn(
          "flex min-w-0 cursor-pointer items-start gap-2.5 [-webkit-tap-highlight-color:transparent]",
          l.disabled && "cursor-not-allowed opacity-50",
          card() &&
            "rounded-lg bg-card px-3 py-2.5 shadow-[0_0_0_0.5px_rgba(0,0,0,0.08),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] transition-[box-shadow,background-color] duration-200 hover:shadow-[0_0_0_0.5px_rgba(0,0,0,0.08),0_4px_12px_-6px_rgba(0,0,0,0.09),0_1px_2px_0_rgba(0,0,0,0.05)] has-checked:bg-black/[0.025] dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.14),0_1px_2px_0_rgba(0,0,0,0.4)] dark:has-checked:bg-white/[0.045]",
        )}
      >
        <span class="relative grid h-5 w-4 shrink-0 place-items-center">
          <input
            {...rest}
            id={inputId()}
            type="checkbox"
            disabled={l.disabled}
            ref={(el) => {
              // indeterminate is a property, not an attribute
              createEffect(() => (el.indeterminate = !!l.indeterminate));
              if (typeof l.ref === "function") l.ref(el);
            }}
            aria-invalid={l.error ? true : undefined}
            aria-describedby={describedBy()}
            class="peer absolute -inset-1.5 m-0 size-[calc(100%+12px)] cursor-[inherit] opacity-0"
          />
          <span
            aria-hidden="true"
            class={cn(
              "pointer-events-none grid size-4 place-items-center rounded-[4.5px] bg-card text-white transition-[background-color,box-shadow,transform] duration-150 dark:text-[#161618]",
              "shadow-[inset_0_0_0_1px_rgba(0,0,0,0.18),0_1px_1px_rgba(0,0,0,0.04)] peer-hover:peer-enabled:shadow-[inset_0_0_0_1px_rgba(0,0,0,0.32),0_1px_1px_rgba(0,0,0,0.04)]",
              "dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.22)] dark:peer-hover:peer-enabled:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.36)]",
              "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-[#0060e2b3] peer-active:peer-enabled:scale-90",
              "peer-checked:bg-black/88 peer-checked:shadow-none peer-indeterminate:bg-black/88 peer-indeterminate:shadow-none",
              "dark:peer-checked:bg-white/90 dark:peer-indeterminate:bg-white/90",
              l.error && "shadow-[inset_0_0_0_1px_#c4320a] dark:shadow-[inset_0_0_0_1px_#ff8a7a]",
            )}
          >
            <svg
              viewBox="0 0 16 16"
              class="block size-4 fill-none stroke-current stroke-[1.8] [stroke-linecap:round] [stroke-linejoin:round]"
            >
              <path
                d="M4 8.5 6.75 11.25 12 5"
                pathLength={1}
                class="[stroke-dasharray:1] [stroke-dashoffset:1] in-[.peer:checked:not(:indeterminate)+*]:transition-[stroke-dashoffset] in-[.peer:checked:not(:indeterminate)+*]:delay-[40ms] in-[.peer:checked:not(:indeterminate)+*]:duration-[260ms] in-[.peer:checked:not(:indeterminate)+*]:[stroke-dashoffset:0]"
              />
              <path
                d="M4.5 8h7"
                pathLength={1}
                class="[stroke-dasharray:1] [stroke-dashoffset:1] in-[.peer:indeterminate+*]:transition-[stroke-dashoffset] in-[.peer:indeterminate+*]:duration-200 in-[.peer:indeterminate+*]:[stroke-dashoffset:0]"
              />
            </svg>
          </span>
        </span>
        <Show when={l.label != null || l.description != null}>
          <span class="grid min-w-0">
            <Show when={l.label != null}>
              <span class={cn("[overflow-wrap:anywhere]", card() && "font-medium")}>{l.label}</span>
            </Show>
            <Show when={l.description != null}>
              <span id={`${auto}-desc`} class="text-xs text-black/45 dark:text-white/45">
                {l.description}
              </span>
            </Show>
          </span>
        </Show>
      </label>
      <Show when={shows(l.error)}>
        <p
          id={`${auto}-error`}
          aria-live="polite"
          class={cn(
            "m-0 animate-in text-xs text-[#c4320a] duration-200 fade-in slide-in-from-top-1 dark:text-[#ff8a7a]",
            card() ? "ms-0.5" : "ms-[26px]",
          )}
        >
          {l.error}
        </p>
      </Show>
    </div>
  );
}
