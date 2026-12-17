/*
 * FormField – ported from affectUI "Form Field" (clean style).
 * Source: https://www.affectui.com/components/form-field
 *         https://github.com/flohoeller/affectui/blob/main/components/form-field-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA. Solid can't clone elements, so the control is wired with a
 * render function: `{(c) => <Input {...c} />}`.
 */
import { createUniqueId, Show, splitProps, type JSX } from "solid-js";
import { cn } from "~/lib/utils";

/** What the field hands its control – spread it onto the element that takes focus */
export type FormFieldControlProps = {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
  "aria-required"?: true;
  required?: true;
  disabled?: true;
};

/** The label's id – for controls a <label> can't name (a radio group), pass it as aria-labelledby */
export type FormFieldMeta = { labelId: string };

export type FormFieldProps = Omit<JSX.HTMLAttributes<HTMLDivElement>, "children"> & {
  label?: JSX.Element;
  /** A quiet line under the control – the error takes its place while there is one */
  hint?: JSX.Element;
  /** Marks the control invalid and shows this in place of the hint; true marks it without a message */
  error?: JSX.Element | boolean;
  /** A small mark after the label, and required on the control */
  required?: boolean;
  /** "Optional" next to the label */
  optional?: boolean;
  /** Under the control at the end, e.g. "12/40" */
  counter?: JSX.Element;
  disabled?: boolean;
  /** The control's id – made up when left out */
  for?: string;
  /** A function that spreads the ids and aria attributes onto the control, or a control that already has id=`for` */
  children: JSX.Element | ((control: FormFieldControlProps, meta: FormFieldMeta) => JSX.Element);
};

const shows = (v: unknown) => v != null && typeof v !== "boolean" && v !== "";

/** The frame around any control: label, required mark or "Optional", a hint, an error in its place and a count */
export function FormField(props: FormFieldProps) {
  const [l, rest] = splitProps(props, [
    "label",
    "hint",
    "error",
    "required",
    "optional",
    "counter",
    "disabled",
    "for",
    "class",
    "children",
  ]);
  const auto = createUniqueId();
  const controlId = () => l.for ?? `${auto}-control`;
  const messageId = `${auto}-message`;
  const counterId = `${auto}-count`;
  const isError = () => shows(l.error);
  const message = () => (isError() ? (l.error as JSX.Element) : shows(l.hint) ? l.hint : null);
  const control = (): FormFieldControlProps => ({
    id: controlId(),
    "aria-describedby":
      [message() ? messageId : null, shows(l.counter) ? counterId : null].filter(Boolean).join(" ") ||
      undefined,
    "aria-invalid": l.error ? true : undefined,
    "aria-required": l.required ? true : undefined,
    required: l.required ? true : undefined,
    disabled: l.disabled ? true : undefined,
  });
  const body = () => {
    const c = l.children;
    if (typeof c !== "function") return c;
    return (c as (p: FormFieldControlProps, m: FormFieldMeta) => JSX.Element)(control(), {
      labelId: `${auto}-label`,
    });
  };

  return (
    <div
      {...rest}
      class={cn("flex min-w-0 flex-col gap-1.5 text-[13px] leading-5", l.disabled && "opacity-55", l.class)}
    >
      <Show when={l.label != null}>
        <div class="flex min-w-0 items-baseline gap-1.5">
          <label id={`${auto}-label`} for={controlId()} class="min-w-0 cursor-default font-medium">
            {l.label}
            <Show when={l.required}>
              <span
                aria-hidden="true"
                class="ms-0.5 font-normal whitespace-nowrap text-black/45 dark:text-white/45"
              >
                *
              </span>
            </Show>
          </label>
          <Show when={l.optional && !l.required}>
            <span class="shrink-0 text-xs text-black/45 dark:text-white/45">Optional</span>
          </Show>
        </div>
      </Show>
      {body()}
      <Show when={message() || shows(l.counter)}>
        <div class="flex min-w-0 items-start gap-3">
          <Show when={isError()} fallback={<Message id={messageId}>{message()}</Message>}>
            <Message id={messageId} error>
              {message()}
            </Message>
          </Show>
          <Show when={shows(l.counter)}>
            <span
              id={counterId}
              class="ms-auto shrink-0 text-xs whitespace-nowrap text-black/30 tabular-nums dark:text-white/30"
            >
              {l.counter}
            </span>
          </Show>
        </div>
      </Show>
    </div>
  );
}

/** The hint, or the error in its place – it eases in, so the form below doesn't jump */
function Message(props: { id: string; error?: boolean; children: JSX.Element }) {
  return (
    <p
      id={props.id}
      dir="auto"
      aria-live={props.error ? "polite" : undefined}
      class={cn(
        "m-0 min-w-0 flex-1 animate-in text-xs [overflow-wrap:anywhere] duration-200 fade-in slide-in-from-top-0.5",
        props.error ? "text-[#c4320a] dark:text-[#ff8a7a]" : "text-black/45 dark:text-white/45",
      )}
    >
      {props.children}
    </p>
  );
}
