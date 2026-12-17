import { For } from "solid-js";
import { Input, Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { Field } from "./AgentFormParts";

/** The structured prompt profile (layer 2 in oce-svc): lists are one item per line. */
export type ProfileValues = { role: string; goals: string; do: string; dont: string; output_format: string };
/** Each field's label is `agentForm.profile.<key>`, resolved at render. */
const FIELDS: { key: keyof ProfileValues; area: boolean }[] = [
  { key: "role", area: true },
  { key: "goals", area: true },
  { key: "do", area: true },
  { key: "dont", area: true },
  { key: "output_format", area: false },
];

export function AgentProfileFields(props: {
  values: ProfileValues;
  set: (key: keyof ProfileValues, value: string) => void;
  open: boolean;
  /** Keeps the caller's open state in step when the person folds the section by hand. */
  onToggle?: (open: boolean) => void;
}) {
  return (
    <details
      open={props.open}
      onToggle={(e) => props.onToggle?.(e.currentTarget.open)}
      class="rounded-md border px-3 py-2 text-sm"
    >
      <summary class="cursor-pointer font-medium select-none">{t("agentForm.profile.title")}</summary>
      <p class="mt-1 text-xs text-muted-foreground">{t("agentForm.profile.hint")}</p>
      <div class="mt-3 flex flex-col gap-3">
        <For each={FIELDS}>
          {(f) => (
            <Field label={t(`agentForm.profile.${f.key}`)} for={`profile-${f.key}`}>
              {f.area ? (
                <Textarea
                  id={`profile-${f.key}`}
                  rows={2}
                  value={props.values[f.key]}
                  onInput={(e) => props.set(f.key, e.currentTarget.value)}
                />
              ) : (
                <Input
                  id={`profile-${f.key}`}
                  value={props.values[f.key]}
                  onInput={(e) => props.set(f.key, e.currentTarget.value)}
                />
              )}
            </Field>
          )}
        </For>
      </div>
    </details>
  );
}
