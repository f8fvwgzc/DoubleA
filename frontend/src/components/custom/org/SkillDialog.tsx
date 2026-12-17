import { createSignal, Show } from "solid-js";
import { createStore } from "solid-js/store";
import { SKILL_KEY_RE, useSaveSkill, type SkillDoc } from "~/api/mutations/skills";
import { Field, slug } from "~/components/custom/agents/AgentFormParts";
import { Button } from "~/components/ui/button";
import * as D from "~/components/ui/dialog";
import { Input, Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { serverErrors, type FieldErrors } from "~/lib/form";
import { cn } from "~/lib/utils";
import { confirm } from "~/stores/dialog";
import { INVALID } from "./fieldErrors";
import { SkillView } from "./SkillView";

type Values = { key: string; name: string; description: string; body: string };
const FIELDS = ["key", "name", "description", "body"] as const;
/** Key for messages not tied to a field (see ~/lib/form). */
const FORM = "_form";

/**
 * Create, edit or read one skill of the registry; mount it once per opening (a keyed `<Show>`). The key is
 * set once, when the skill is created (PUT is an upsert by key, so a new skill may not reuse a taken key).
 * `readOnly` (people without `agent.manage`) shows the SKILL.md body without a form.
 */
export function SkillDialog(props: {
  skill?: SkillDoc;
  readOnly?: boolean;
  /** Keys already in the registry: a new skill may not take one. */
  taken: string[];
  onClose: () => void;
}) {
  const save = useSaveSkill();
  const first = props.skill;
  const editing = !!first;
  const [v, setV] = createStore<Values>({
    key: first?.key ?? "",
    name: first?.name ?? "",
    description: first?.description ?? "",
    body: first?.body ?? "",
  });
  let keyTouched = editing;
  const [errors, setErrors] = createSignal<FieldErrors>({});
  const set = (f: keyof Values, x: string) => (setV(f, x), setErrors((e) => ({ ...e, [f]: "", [FORM]: "" })));
  const onName = (x: string) => (set("name", x), !keyTouched && setV("key", slug(x)));

  const validate = (): FieldErrors => {
    const e: FieldErrors = {};
    const n = v.name.trim();
    if (!editing && !SKILL_KEY_RE.test(v.key)) e.key = t("skills.errors.keyInvalid");
    else if (!editing && props.taken.includes(v.key)) e.key = t("skills.errors.keyTaken");
    if (!n) e.name = t("skills.errors.nameRequired");
    else if (n.length > 200) e.name = t("skills.errors.nameTooLong");
    return e;
  };
  // A 422's messages on their fields; anything else (403, 5xx, a message for no field) as one line.
  const fail = (err: unknown) => {
    const e = serverErrors(err);
    setErrors(FIELDS.some((f) => e[f]) ? e : { [FORM]: e[FORM] ?? Object.values(e)[0] });
  };
  const submit = (ev: Event) => {
    ev.preventDefault();
    if (props.readOnly || save.isPending) return;
    const e = validate();
    if (Object.keys(e).length) {
      setErrors(e);
      return document.getElementById(e.key ? "skill-key" : "skill-name")?.focus();
    }
    const body = { ...v, name: v.name.trim(), description: v.description.trim() };
    save.mutate(body, { onSuccess: props.onClose, onError: fail });
  };
  /** Something differs from what the dialog opened with (a new skill: anything typed). */
  const dirty = () => !props.readOnly && FIELDS.some((f) => v[f] !== (first?.[f] ?? ""));
  let asking = false;
  // Closing mid-save would drop the save's error: wait for the answer. Esc, Cancel and an outside click
  // ask before they throw away an edit (the SKILL.md body can be long).
  const close = async () => {
    if (save.isPending || asking) return;
    if (dirty()) {
      asking = true;
      const yes = await confirm({
        title: t("skills.dialog.discardTitle"),
        description: t("skills.dialog.discardBody"),
        confirmLabel: t("skills.dialog.discard"),
        cancelLabel: t("skills.dialog.keepEditing"),
        destructive: true,
      });
      asking = false;
      if (!yes) return;
    }
    props.onClose();
  };

  return (
    <D.Dialog open onOpenChange={(o) => !o && void close()}>
      <D.DialogContent class="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <D.DialogHeader>
          <D.DialogTitle>
            {props.readOnly && first
              ? first.name
              : first
                ? t("skills.dialog.editTitle", first.name)
                : t("skills.dialog.newTitle")}
          </D.DialogTitle>
          <D.DialogDescription>
            {props.readOnly && first
              ? t("skills.dialog.viewDesc", first.key, t("skills.version", first.version))
              : t("skills.dialog.desc")}
          </D.DialogDescription>
        </D.DialogHeader>
        <Show when={!props.readOnly} fallback={<SkillView skill={first} />}>
          <form id="skill-form" novalidate onSubmit={submit} class="flex flex-col gap-4">
            <div class="grid gap-4 sm:grid-cols-2">
              <Field label={t("skills.fields.name")} for="skill-name" error={errors().name}>
                <Input
                  id="skill-name"
                  class={INVALID}
                  aria-invalid={!!errors().name}
                  value={v.name}
                  onInput={(e) => onName(e.currentTarget.value)}
                />
              </Field>
              <Field
                label={t("skills.fields.key")}
                for="skill-key"
                error={errors().key}
                hint={t("skills.fields.keyHint")}
              >
                <Input
                  id="skill-key"
                  class={cn("font-mono", INVALID, editing && "text-muted-foreground")}
                  readOnly={editing}
                  spellcheck={false}
                  autocomplete="off"
                  aria-invalid={!!errors().key}
                  value={v.key}
                  onInput={(e) => ((keyTouched = true), set("key", e.currentTarget.value.trim()))}
                />
              </Field>
            </div>
            <Field
              label={t("skills.fields.description")}
              for="skill-desc"
              error={errors().description}
              hint={t("skills.fields.descriptionHint")}
            >
              <Input
                id="skill-desc"
                value={v.description}
                onInput={(e) => set("description", e.currentTarget.value)}
              />
            </Field>
            <Field
              label={t("skills.fields.body")}
              for="skill-body"
              error={errors().body}
              hint={t("skills.fields.bodyHint")}
            >
              <Textarea
                id="skill-body"
                rows={16}
                spellcheck={false}
                class="resize-y font-mono text-xs leading-relaxed"
                placeholder={t("skills.fields.bodyPlaceholder")}
                value={v.body}
                onInput={(e) => set("body", e.currentTarget.value)}
                onKeyDown={(e) => e.key === "Enter" && (e.metaKey || e.ctrlKey) && submit(e)}
              />
            </Field>
            <Show when={errors()[FORM]}>
              <p
                role="alert"
                class="rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive"
              >
                {errors()[FORM]}
              </p>
            </Show>
          </form>
        </Show>
        <D.DialogFooter>
          <Button variant="outline" onClick={() => void close()} disabled={save.isPending}>
            {props.readOnly ? t("common.close") : t("common.cancel")}
          </Button>
          <Show when={!props.readOnly}>
            <Button type="submit" form="skill-form" disabled={save.isPending}>
              {save.isPending ? t("common.saving") : first ? t("common.save") : t("skills.dialog.submit")}
            </Button>
          </Show>
        </D.DialogFooter>
      </D.DialogContent>
    </D.Dialog>
  );
}
