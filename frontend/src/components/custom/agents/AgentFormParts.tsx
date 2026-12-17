import { For, Show, type JSX, type ParentProps } from "solid-js";
import { Button } from "~/components/ui/button";
import { DialogFooter } from "~/components/ui/dialog";
import { Label } from "~/components/ui/input";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

/** One labelled field with an optional hint and its validation message. */
export function Field(
  props: ParentProps<{ label: string; for?: string; labelId?: string; hint?: string; error?: string }>,
) {
  return (
    <div class="flex flex-col gap-1.5">
      <Label id={props.labelId} for={props.for}>
        {props.label}
      </Label>
      {props.children}
      <Show
        when={props.error}
        fallback={props.hint && <p class="text-xs text-muted-foreground">{props.hint}</p>}
      >
        <p role="alert" class="text-xs text-destructive">
          {props.error}
        </p>
      </Show>
    </div>
  );
}

/** Multi-select as a list of checkboxes (teams, skills). A disabled option is shown but locked. */
export function CheckList(props: {
  label: string;
  options: { value: string; label: string; hint?: string; disabled?: boolean }[];
  value: string[];
  onChange: (v: string[]) => void;
  empty?: JSX.Element;
  error?: string;
}) {
  const toggle = (v: string, on: boolean) =>
    props.onChange(on ? [...props.value, v] : props.value.filter((x) => x !== v));
  return (
    <fieldset class="flex flex-col gap-1.5">
      <legend class="mb-1.5 text-sm font-medium">{props.label}</legend>
      <Show when={props.options.length} fallback={props.empty}>
        <div class="flex max-h-36 flex-col gap-1 overflow-y-auto rounded-md border p-2">
          <For each={props.options}>
            {(o) => (
              <label class={cn("flex items-center gap-2 text-sm", o.disabled && "opacity-60")}>
                <input
                  type="checkbox"
                  class="size-4 accent-primary"
                  disabled={o.disabled}
                  title={o.disabled ? t("agentForm.teams.notOwner") : undefined}
                  checked={props.value.includes(o.value)}
                  onChange={(e) => toggle(o.value, e.currentTarget.checked)}
                />
                {o.label}
                <Show when={o.hint}>
                  <span class="truncate text-xs text-muted-foreground">{o.hint}</span>
                </Show>
              </label>
            )}
          </For>
        </div>
      </Show>
      <Show when={props.error}>
        <p role="alert" class="text-xs text-destructive">
          {props.error}
        </p>
      </Show>
    </fieldset>
  );
}

/** One checkbox with a hint under its label ("May design new agents"). */
export const CheckField = (props: {
  id: string;
  label: string;
  hint: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) => (
  <div class="flex flex-col gap-0.5">
    <label class="flex items-center gap-2 text-sm font-medium">
      <input
        id={props.id}
        type="checkbox"
        class="size-4 accent-primary"
        aria-describedby={`${props.id}-hint`}
        checked={props.checked}
        onChange={(e) => props.onChange(e.currentTarget.checked)}
      />
      {props.label}
    </label>
    <p id={`${props.id}-hint`} class="pl-6 text-xs text-muted-foreground">
      {props.hint}
    </p>
  </div>
);

/** An error of the whole form: a 403, or the server's own words (409, 400, 503). */
export const FormError = (props: { text?: string }) => (
  <Show when={props.text}>
    <p
      role="alert"
      class="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive"
    >
      {props.text}
    </p>
  </Show>
);

/** Cancel and Save (Create for a new agent) under the agent form; both wait while a save runs. */
export const FormFooter = (props: {
  form: string;
  pending: boolean;
  editing: boolean;
  onCancel: () => void;
}) => (
  <DialogFooter>
    <Button variant="outline" onClick={() => props.onCancel()} disabled={props.pending}>
      {t("common.cancel")}
    </Button>
    <Button type="submit" form={props.form} disabled={props.pending}>
      {props.pending ? t("common.saving") : props.editing ? t("common.save") : t("agentForm.dialog.submit")}
    </Button>
  </DialogFooter>
);

/** The Teams list when it is empty: admins may save an agent with no team, team owners may not. */
export const NoTeams = (props: { admin: boolean }) => (
  <p class="text-xs text-muted-foreground">
    {props.admin ? t("agentForm.teams.emptyAdmin") : t("agentForm.teams.emptyOwner")}
  </p>
);

/** Text area ↔ list, one item per line (profile goals, do, don't). */
export const toLines = (v: string) =>
  v
    .split("\n")
    .map((l) => l.replace(/^\s*[-*]\s*/, "").trim())
    .filter(Boolean);
export const fromLines = (v: unknown) => (Array.isArray(v) ? v.join("\n") : typeof v === "string" ? v : "");

/** "Code reviewer" → "code-reviewer": the agent key, while the person has not typed one. */
export const slug = (name: string) =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^[^a-z]+|-+$/g, "")
    .slice(0, 80);
