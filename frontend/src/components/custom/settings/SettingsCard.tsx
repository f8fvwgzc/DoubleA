import { createUniqueId, Show, type JSX, type ParentProps } from "solid-js";
import { Card, CardDescription } from "~/components/ui/card";
import { Separator } from "~/components/ui/misc";
import { Select } from "~/components/ui/select";

const BODY = {
  form: "flex flex-col gap-4 px-6 py-5",
  rows: "flex flex-col divide-y px-6 py-1",
  flush: "flex flex-col divide-y",
} as const;

/**
 * One settings section as a shadcn Card: title, a muted one-line description, a divider, then the body.
 * `body`: "form" (stacked fields), "rows" (label left, control right, divided) or "flush" (edge-to-edge list).
 */
export function SettingsCard(
  props: ParentProps<{
    title: string;
    description?: string;
    /** Right side of the header, e.g. a count or a small button. */
    action?: JSX.Element;
    body?: keyof typeof BODY;
    class?: string;
  }>,
) {
  const id = createUniqueId();
  return (
    <section aria-labelledby={id} class={props.class}>
      <Card class="gap-0 overflow-hidden py-0">
        <div class="flex items-start justify-between gap-4 px-6 py-5">
          <div class="flex min-w-0 flex-col gap-1.5">
            <h2 id={id} class="leading-none font-semibold">
              {props.title}
            </h2>
            <Show when={props.description}>
              <CardDescription>{props.description}</CardDescription>
            </Show>
          </div>
          {props.action}
        </div>
        <Separator />
        <div class={BODY[props.body ?? "form"]}>{props.children}</div>
      </Card>
    </section>
  );
}

/** A preference row inside a "rows" card: label and hint left, the control right (stacked on narrow screens). */
export function SettingsField(props: ParentProps<{ label: string; hint?: string; note?: string }>) {
  return (
    <div class="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <div class="flex min-w-0 flex-col gap-0.5">
        <p class="text-sm font-medium">{props.label}</p>
        <Show when={props.hint}>
          <p class="text-xs text-muted-foreground">{props.hint}</p>
        </Show>
        <Show when={props.note}>
          <p class="text-xs text-muted-foreground/80">{props.note}</p>
        </Show>
      </div>
      <div class="shrink-0 sm:flex sm:justify-end">{props.children}</div>
    </div>
  );
}

/** One preference as a select row: `options` are [value, label] pairs. */
export function SettingsChoice<T extends string>(props: {
  label: string;
  hint?: string;
  note?: string;
  value: T;
  options: [T, string][];
  onChange: (v: T) => void;
}) {
  return (
    <SettingsField label={props.label} hint={props.hint} note={props.note}>
      <Select
        aria-label={props.label}
        class="w-full sm:w-48"
        value={props.value}
        onChange={(v) => props.onChange(v)}
        options={props.options.map(([value, label]) => ({ value, label }))}
      />
    </SettingsField>
  );
}
