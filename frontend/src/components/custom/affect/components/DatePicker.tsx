/*
 * DatePicker – ported from affectUI "Date Picker" (clean style).
 * Source: https://www.affectui.com/components/date-picker
 *         https://github.com/flohoeller/affectui/blob/main/components/date-picker-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Popover } from "@kobalte/core/popover";
import { Show, children, createUniqueId } from "solid-js";
import { Calendar, ChevronDown } from "lucide-solid";
import { cn } from "~/lib/utils";
import { POPOVER } from "../tones";
import { DatePickerCalendar } from "./DatePickerCalendar";
import { iso } from "./DatePickerDays";
import { createDatePickerState, type DatePickerProps } from "./DatePickerState";

export type { DatePickerProps } from "./DatePickerState";

const SIZE = {
  sm: "h-7 rounded-[6px] ps-2 pe-1.5 pointer-coarse:h-[34px]",
  md: "h-8 rounded-[7px] ps-2.5 pe-2 pointer-coarse:h-[38px]",
  lg: "h-9 rounded-[8px] ps-3 pe-2.5 text-sm pointer-coarse:h-10",
};
/** The Text Field's look – white, a hairline edge that firms up on hover and while open */
const FIELD = cn(
  "group/field flex w-full min-w-0 cursor-pointer items-center gap-2 bg-card text-start text-[13px] text-foreground pointer-coarse:text-base",
  "shadow-[0_0_0_0.5px_rgba(0,0,0,0.08),0_1px_1px_-1px_rgba(0,0,0,0.1),0_1px_2px_0_rgba(0,0,0,0.05)] transition-[box-shadow,background-color] duration-150",
  "hover:shadow-[0_0_0_0.5px_rgba(0,0,0,0.13),0_1px_1px_-1px_rgba(0,0,0,0.12),0_1px_2px_0_rgba(0,0,0,0.06)] data-[expanded]:ring-1 data-[expanded]:ring-black/[0.28]",
  "dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.14),0_1px_2px_0_rgba(0,0,0,0.4)] dark:hover:shadow-[0_0_0_0.5px_rgba(255,255,255,0.2),0_1px_2px_0_rgba(0,0,0,0.4)] dark:data-[expanded]:ring-white/30",
  "outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0060e2b3]",
  "disabled:cursor-not-allowed disabled:bg-black/[0.02] dark:disabled:bg-white/[0.03]",
);
const INVALID =
  "ring-1 ring-[#f04438]/55 data-[expanded]:ring-[#f04438]/55 dark:ring-[#ff6b5f]/50 dark:data-[expanded]:ring-[#ff6b5f]/50";
const QUIET = "text-black/45 dark:text-white/46";
const ICON = "flex-none text-black/45 dark:text-white/50";
/** Text or an element – not true, false, null or an empty string */
const shows = (v: unknown) => v != null && typeof v !== "boolean" && v !== "";

/** One day: a field that opens a month in a small white card – arrow keys move, Enter picks, Esc closes */
export function DatePicker(props: DatePickerProps) {
  const uid = createUniqueId();
  const triggerId = () => props.id ?? `dp-${uid}-trigger`;
  const ids = { label: `dp-${uid}-label`, title: `dp-${uid}-title`, message: `dp-${uid}-message` };
  const label = children(() => props.label);
  const hint = children(() => props.hint);
  const error = children(() => props.error);
  const invalid = () => shows(error());

  const st = createDatePickerState(props);
  const display = () => {
    const v = st.value();
    return v ? st.fmt().long.format(v) : (props.placeholder ?? "Pick a date");
  };

  return (
    <div
      class={cn(
        "flex min-w-0 flex-col gap-1.5 text-[13px] leading-5 antialiased",
        props.disabled && "opacity-55",
        props.class,
      )}
    >
      <Show when={label() != null}>
        <div class="flex min-w-0 items-baseline gap-1.5">
          <label
            id={ids.label}
            for={triggerId()}
            class="min-w-0 cursor-default font-medium wrap-anywhere text-foreground/90"
          >
            {label()}
          </label>
          <Show when={props.optional}>
            <span class={cn("flex-none text-xs leading-4", QUIET)}>Optional</span>
          </Show>
        </div>
      </Show>
      <Popover
        open={st.open()}
        onOpenChange={(o) => (o ? st.show() : st.hide())}
        placement="bottom-start"
        gutter={6}
      >
        <Popover.Trigger
          id={triggerId()}
          class={cn(FIELD, SIZE[props.size ?? "md"] ?? SIZE.md, invalid() && INVALID)}
          aria-label={props["aria-label"] ? `${props["aria-label"]}, ${display()}` : undefined}
          aria-labelledby={
            !props["aria-label"] && label() != null ? `${ids.label} ${triggerId()}` : undefined
          }
          aria-describedby={shows(error()) || shows(hint()) ? ids.message : undefined}
          aria-invalid={invalid() || undefined}
          aria-required={props.required || undefined}
          disabled={props.disabled}
          onKeyDown={(e: KeyboardEvent) => {
            if (st.open() || (e.key !== "ArrowDown" && e.key !== "ArrowUp")) return;
            e.preventDefault();
            st.show();
          }}
        >
          <Calendar size={16} strokeWidth={1.5} class={ICON} aria-hidden="true" />
          <Show
            when={st.value()}
            keyed
            fallback={
              <span class="min-w-0 flex-1 truncate text-black/[0.27] dark:text-white/[0.28]">
                {display()}
              </span>
            }
          >
            {(v) => (
              <span class="min-w-0 flex-1 animate-in truncate tabular-nums animation-duration-240 fade-in-0 slide-in-from-bottom-[3px] motion-reduce:animate-none">
                {st.fmt().value.format(v)}
              </span>
            )}
          </Show>
          <ChevronDown
            size={14}
            strokeWidth={1.8}
            aria-hidden="true"
            class={cn(ICON, "transition-transform duration-[240ms] group-data-[expanded]/field:rotate-180")}
          />
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            ref={(el) => st.setPanel(el)}
            aria-labelledby={ids.title}
            onOpenAutoFocus={(e: Event) => {
              e.preventDefault();
              st.focusDay();
            }}
            class={cn(
              POPOVER,
              "z-50 w-[240px] max-w-[calc(100vw-16px)] origin-(--kb-popover-content-transform-origin) overflow-hidden p-2 text-[13px] leading-5 outline-none pointer-coarse:w-[296px]",
              "animate-in animation-duration-200 fade-in-0 zoom-in-[0.98] data-[closed]:animate-out data-[closed]:fade-out-0 data-[closed]:zoom-out-[0.98] motion-reduce:animate-none",
            )}
          >
            <DatePickerCalendar
              month={st.month()}
              dir={st.dir()}
              focus={st.focus()}
              value={st.value()}
              today={st.today()}
              weekStart={st.weekStart()}
              fmt={st.fmt()}
              titleId={ids.title}
              blocked={st.blocked}
              canPrev={st.canPrev()}
              canNext={st.canNext()}
              onShift={st.shift}
              onMove={st.move}
              onFocusDay={st.setFocus}
              onPick={st.pick}
              onPress={st.press}
            />
          </Popover.Content>
        </Popover.Portal>
      </Popover>
      <Show when={props.name}>
        <input type="hidden" name={props.name} value={st.value() ? iso(st.value()!) : ""} />
      </Show>
      <Show when={shows(error()) || shows(hint())}>
        <p
          id={ids.message}
          aria-live={invalid() ? "polite" : undefined}
          class={cn(
            "m-0 animate-in text-xs leading-4 wrap-anywhere animation-duration-260 fade-in-0 slide-in-from-top-[3px] motion-reduce:animate-none",
            invalid() ? "text-[#c4320a] dark:text-[#ff8a7a]" : QUIET,
          )}
        >
          {invalid() ? error() : hint()}
        </p>
      </Show>
    </div>
  );
}
