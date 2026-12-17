import { createUniqueId, For } from "solid-js";
import { t } from "~/i18n";
import { FieldError } from "../common/FieldError";

/** Preset colors for teams and projects. The first is the server's default (#6366f1). */
export const SWATCHES = [
  { value: "#6366f1", name: "indigo" },
  { value: "#3b82f6", name: "blue" },
  { value: "#14b8a6", name: "teal" },
  { value: "#22c55e", name: "green" },
  { value: "#f59e0b", name: "amber" },
  { value: "#ef4444", name: "red" },
  { value: "#ec4899", name: "pink" },
  { value: "#64748b", name: "slate" },
] as const;
export const DEFAULT_COLOR: string = SWATCHES[0].value;

/**
 * A row of color swatches as a native radio group: Tab enters at the chosen color, the arrow keys move
 * and choose. Each swatch is named for screen readers ("Indigo"); the chosen one gets a ring. `register`
 * hands the group to the form, which focuses its chosen swatch when the color has an error.
 */
export function ColorSwatches(props: {
  label: string;
  value: string;
  error?: string;
  register?: (el: HTMLElement) => void;
  onChange: (color: string) => void;
}) {
  const name = createUniqueId();
  const labelId = createUniqueId();
  const errId = createUniqueId();
  return (
    <div
      ref={(el) => props.register?.(el)}
      role="radiogroup"
      aria-labelledby={labelId}
      aria-invalid={props.error ? true : undefined}
      aria-describedby={props.error ? errId : undefined}
      class="flex flex-col gap-1.5"
    >
      <span id={labelId} class="text-sm leading-none font-medium select-none">
        {props.label}
      </span>
      <div class="flex flex-wrap items-center gap-2 py-1">
        <For each={SWATCHES}>
          {(s) => (
            <label class="relative flex cursor-pointer" title={t(`org.createTeam.colors.${s.name}`)}>
              <input
                type="radio"
                class="peer sr-only"
                name={name}
                value={s.value}
                checked={props.value.toLowerCase() === s.value}
                aria-label={t(`org.createTeam.colors.${s.name}`)}
                onChange={() => props.onChange(s.value)}
              />
              <span
                aria-hidden="true"
                class="block size-6 rounded-full ring-offset-2 ring-offset-background transition-shadow peer-checked:ring-2 peer-checked:ring-foreground peer-focus-visible:outline-2 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-ring motion-reduce:transition-none"
                style={{ "background-color": s.value }}
              />
            </label>
          )}
        </For>
      </div>
      <FieldError id={errId} message={props.error} />
    </div>
  );
}
