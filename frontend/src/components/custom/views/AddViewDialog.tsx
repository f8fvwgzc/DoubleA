import { useNavigate } from "@solidjs/router";
import { createEffect, createSignal, createUniqueId, on, Show } from "solid-js";
import { useCreateView, useUpdateView, viewIn } from "~/api/mutations/views";
import type { ViewOut } from "~/api/types";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toViewFilters, type WorkFilter } from "~/lib/workFilter";
import type { WorkLayout } from "~/stores/prefs";
import { toast } from "~/stores/toast";
import { clearWorkFilter } from "~/stores/workFilter";
import { describedBy, noImeSubmit } from "../team/formKit";
import { FormField } from "../team/FormField";
import { DescriptionField, FormFooter } from "../team/FormParts";
import { ShareCheckbox } from "./ShareCheckbox";
import { ViewSummary } from "./ViewSummary";

const MAX_NAME = 200;

/**
 * "Add view" (R85), like Linear: a name, an optional description and "Share with workspace". Saves the
 * board's current filter and layout (shown read-only in the dialog) with the project and team, then opens
 * the view. With `view` it edits
 * that view's name, description and sharing instead (its filters stay). `from` is the scope whose draft
 * the new view takes over (cleared on success).
 */
export function AddViewDialog(props: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projectId: string;
  teamId: string;
  base: string;
  filter: WorkFilter;
  layout: WorkLayout;
  /** The project's milestones, to name a milestone filter in the summary. */
  milestones?: { id: string; name: string }[];
  view?: ViewOut;
  from?: string;
}) {
  const s = useSession();
  const navigate = useNavigate();
  const create = useCreateView();
  const update = useUpdateView();
  const [name, setName] = createSignal("");
  const [description, setDescription] = createSignal("");
  const [shared, setShared] = createSignal(false);
  const [error, setError] = createSignal<string>();
  const [busy, setBusy] = createSignal(false);
  let nameEl: HTMLInputElement | undefined;
  const ids = { name: createUniqueId(), nameErr: createUniqueId() };
  const editing = () => !!props.view;
  const allowed = () =>
    !s.readOnly() &&
    (props.view
      ? props.view.owner_id === s.me()?.user.id || s.can("workspace.update")
      : s.can("view.create"));

  createEffect(
    on(
      () => props.open,
      (o) => {
        if (!o) return;
        setName(props.view?.name ?? "");
        setDescription(props.view?.description ?? "");
        setShared(props.view?.shared ?? false);
        setError(undefined);
        setBusy(false);
      },
    ),
  );

  const close = () => props.onOpenChange(false);
  const save = async (n: string) => {
    const desc = description().trim() || null;
    if (props.view) {
      const body = viewIn(props.view, { name: n, description: desc, shared: shared() });
      await update.mutateAsync({ id: props.view.id, body });
      toast.success(t("views.saved"));
      return close();
    }
    const view = await create.mutateAsync({
      name: n,
      description: desc,
      shared: shared(),
      project_id: props.projectId,
      team_id: props.teamId,
      filters: toViewFilters(props.filter),
      layout: props.layout,
      group_by: "status",
      order_by: "priority",
    });
    if (props.from) clearWorkFilter(props.from);
    toast.success(t("views.created", view.name));
    close();
    navigate(`${props.base}/view/${view.id}`);
  };

  const submit = async (ev: Event) => {
    ev.preventDefault();
    if (busy() || !allowed()) return;
    const n = name().trim();
    const problem = !n
      ? t("views.dialog.nameRequired")
      : n.length > MAX_NAME
        ? t("views.dialog.nameTooLong", MAX_NAME)
        : undefined;
    if (problem) {
      setError(problem);
      return nameEl?.focus();
    }
    setBusy(true);
    try {
      await save(n);
    } catch {
      /* the mutation already showed why in a toast; the form keeps what was typed */
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} aria-busy={busy()} class="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{editing() ? t("views.dialog.editTitle") : t("views.dialog.addTitle")}</DialogTitle>
            <DialogDescription>
              {editing() ? t("views.dialog.editDesc") : t("views.dialog.addDesc")}
            </DialogDescription>
          </DialogHeader>
          <FormField for={ids.name} label={t("views.dialog.name")} errorId={ids.nameErr} error={error()}>
            <Input
              ref={(el) => (nameEl = el)}
              id={ids.name}
              autofocus
              autocomplete="off"
              maxLength={MAX_NAME}
              placeholder={t("views.dialog.namePlaceholder")}
              aria-required="true"
              aria-invalid={error() ? true : undefined}
              aria-describedby={describedBy(error() && ids.nameErr)}
              value={name()}
              onInput={(e) => {
                setName(e.currentTarget.value);
                setError(undefined);
              }}
              onKeyDown={noImeSubmit}
            />
          </FormField>
          <DescriptionField
            label={t("views.dialog.description")}
            placeholder={t("views.dialog.descriptionPlaceholder")}
            value={description()}
            register={() => undefined}
            onInput={setDescription}
          />
          <ShareCheckbox checked={shared()} onChange={setShared} />
          <Show when={!editing()}>
            <ViewSummary
              filter={props.filter}
              layout={props.layout}
              teamId={props.teamId}
              milestones={props.milestones}
            />
          </Show>
          <FormFooter
            busy={busy()}
            blocked={!allowed()}
            error={
              allowed()
                ? undefined
                : t(editing() ? "views.dialog.forbiddenEdit" : "views.dialog.forbiddenCreate")
            }
            submit={editing() ? t("views.dialog.save") : t("views.dialog.submit")}
            submitting={editing() ? t("views.dialog.saving") : t("views.dialog.submitting")}
            onCancel={close}
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}
