import { createEffect, createSignal, createUniqueId, Show, untrack } from "solid-js";
import { createStore } from "solid-js/store";
import { useCreateIssue } from "~/api/mutations/issues";
import { PRIORITIES, priorityLabel, statusLabel } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "~/components/ui/dialog";
import { Input, Textarea } from "~/components/ui/input";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { isSubmitKey, modKey } from "~/lib/hotkeys";
import { useLookup } from "~/lib/lookup";
import { newIssueScope } from "~/stores/newIssueScope";
import { FieldError } from "../common/FieldError";
import { FormSelect } from "../common/FormSelect";
import { EMPTY, fromBody, fromServer, loadForm, validate, type Form } from "./newIssueForm";
import { StatusIcon } from "./StatusIcon";

/** No status: every issue starts in Backlog (R85). */
export type NewIssueDefaults = { projectId?: string; teamId?: string; assigneeId?: string };

/** One dialog for the whole app. Open it from anywhere: openNewIssue({ projectId }) or hotkey "c". */
const [opened, setOpened] = createSignal<NewIssueDefaults | null>(null);
/**
 * A no-op while open: a stray "c" (on a select or button in the dialog) must not reset the form. With no
 * defaults (hotkey, sidebar) the page in view gives them: a project page its project (stores/newIssueScope).
 */
export const openNewIssue = (d?: NewIssueDefaults) => {
  if (!untrack(opened)) setOpened(d ?? newIssueScope() ?? {});
};

export function NewIssueDialog() {
  const l = useLookup();
  const [form, setForm] = createStore({ ...EMPTY });
  const [errors, setErrors] = createSignal<Record<string, string>>({});
  // The dialog closes on submit; a refused create opens it again with the text and the reason.
  let restore: { form: Form; errors: Record<string, string> } | undefined;
  const create = useCreateIssue((body, e) => {
    if (untrack(opened)) return; // a new draft is open: keep it (the toast says what failed)
    restore = { form: fromBody(body), errors: fromServer(e) };
    setOpened({});
  });
  const titleErr = createUniqueId();
  const projectErr = createUniqueId();
  const formErr = createUniqueId();
  let titleEl: HTMLInputElement | undefined;
  let projectEl: HTMLButtonElement | undefined;
  const projects = () => {
    const d = opened();
    return l.projects().filter((p) => !d?.teamId || p.team_id === d.teamId);
  };
  createEffect(() => {
    const d = opened();
    if (!d) return;
    void loadForm().catch(() => undefined); // warm the chunk while the user types
    const r = restore;
    restore = undefined;
    setErrors(r?.errors ?? {});
    setForm(
      r?.form ?? {
        ...EMPTY,
        // untracked: a projects refetch while the dialog is open must not wipe what was typed
        projectId: d.projectId ?? untrack(projects)[0]?.id ?? "",
        assignee: d.assigneeId ?? "",
      },
    );
  });
  // Projects still loading when the dialog opened: pick the first one once they arrive.
  createEffect(() => {
    const first = projects()[0];
    if (opened() && !form.projectId && first) setForm("projectId", first.id);
  });
  const edit = <K extends keyof typeof EMPTY>(key: K, value: (typeof EMPTY)[K], field: string = key) => {
    setForm(key, value as never);
    if (!errors()[field]) return;
    const next = { ...errors() };
    delete next[field];
    setErrors(next);
  };
  let busy = false;
  const submit = async (e: Event) => {
    e.preventDefault();
    if (busy) return;
    busy = true;
    const r = await validate({
      project_id: form.projectId,
      title: form.title,
      description: form.description || null,
      priority: form.priority,
      assignee_id: form.assignee || null,
      label_ids: [],
    }).finally(() => (busy = false));
    if (!r.ok) {
      setErrors(r.errors);
      // Focus the first invalid field, so the message is read out (a click leaves focus on the button).
      (r.errors.title ? titleEl : projectEl)?.focus();
      return;
    }
    if (opened() === null) return; // closed while zod was loading
    create.mutate(r.data);
    setOpened(null);
  };
  const onKey = (e: KeyboardEvent) => isSubmitKey(e) && void submit(e);
  return (
    <Dialog open={opened() !== null} onOpenChange={(o) => !o && setOpened(null)}>
      <DialogContent class="sm:max-w-2xl">
        <form onSubmit={submit} class="flex flex-col gap-3">
          <DialogHeader>
            <DialogTitle>{t("issues.new.heading")}</DialogTitle>
          </DialogHeader>
          <Input
            ref={(el) => (titleEl = el)}
            autofocus
            placeholder={t("issues.new.titlePlaceholder")}
            aria-label={t("issues.new.title")}
            aria-invalid={errors().title ? true : undefined}
            aria-describedby={
              [errors().title && titleErr, errors()["_form"] && formErr].filter(Boolean).join(" ") ||
              undefined
            }
            value={form.title}
            onInput={(e) => edit("title", e.currentTarget.value)}
            onKeyDown={onKey}
          />
          <FieldError id={titleErr} message={errors().title} />
          <Textarea
            rows={4}
            placeholder={t("issues.new.descriptionPlaceholder")}
            aria-label={t("issues.new.description")}
            value={form.description}
            onInput={(e) => edit("description", e.currentTarget.value)}
            onKeyDown={onKey}
          />
          <div class="flex flex-wrap gap-2">
            <FormSelect
              ref={(el) => (projectEl = el)}
              aria-label={t("issues.new.project")}
              aria-invalid={!!errors().project_id}
              aria-describedby={errors().project_id ? projectErr : undefined}
              class="w-44"
              value={form.projectId}
              onChange={(v) => edit("projectId", v, "project_id")}
              options={projects().map((p) => ({ value: p.id, label: p.name }))}
            />
            {/* Not a choice: new issues always start in Backlog (R85). */}
            <span
              class="inline-flex h-9 items-center gap-1.5 rounded-md border border-input px-3 text-sm text-muted-foreground"
              title={t("issues.new.startsInBacklog")}
            >
              <span aria-hidden="true" class="contents">
                <StatusIcon status="Backlog" />
                {statusLabel("Backlog")}
              </span>
              <span class="sr-only">{t("issues.new.startsInBacklog")}</span>
            </span>
            <Select
              aria-label={t("issues.new.priority")}
              class="w-36"
              value={form.priority}
              onChange={(v) => edit("priority", v)}
              options={PRIORITIES.map((p) => ({ value: p as number, label: priorityLabel(p) }))}
            />
            <Select
              aria-label={t("issues.new.assignee")}
              class="w-44"
              value={form.assignee}
              onChange={(v) => edit("assignee", v)}
              options={[
                { value: "", label: t("issues.new.noAssignee") },
                ...l.members().map((m) => ({
                  value: m.user.id,
                  label: m.user.kind === "agent" ? t("issues.new.agentName", m.user.name) : m.user.name,
                })),
              ]}
            />
          </div>
          {/* role=alert: a refused create reopens the dialog with these errors already set. */}
          <Show when={errors().project_id || errors()["_form"]}>
            <div role="alert" class="flex flex-col gap-1">
              <FieldError id={projectErr} message={errors().project_id} />
              <FieldError id={formErr} message={errors()["_form"]} />
            </div>
          </Show>
          <Show when={projects().length === 0}>
            <p class="text-sm text-muted-foreground">{t("issues.new.noProject")}</p>
          </Show>
          <DialogFooter class="items-center gap-3">
            <span class="hidden text-xs text-muted-foreground sm:inline">
              {t("issues.new.submitHint", modKey())}
            </span>
            <Button type="submit" disabled={projects().length === 0}>
              {t("issues.new.submit")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
