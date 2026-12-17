import { useNavigate } from "@solidjs/router";
import { createEffect, createSignal, createUniqueId, on } from "solid-js";
import { createStore } from "solid-js/store";
import { failed } from "~/api/mutations/feedback";
import { useCreateTeam } from "~/api/mutations/teams";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import { teamUrl } from "~/lib/links";
import { useSession } from "~/lib/session";
import { prefs, toggleTeam } from "~/stores/prefs";
import { toast } from "~/stores/toast";
import { ColorSwatches } from "./ColorSwatches";
import { describedBy, focusFirst, noImeSubmit, refusal, upperInput, without, type Errors } from "./formKit";
import { FormField } from "./FormField";
import { DescriptionField, FormFooter } from "./FormParts";
import {
  EMPTY,
  KEY_RE,
  keyFromName,
  loadTeamRules,
  TEAM_FIELDS,
  validateTeam,
  type TeamForm,
} from "./teamForm";

const [open, setOpen] = createSignal(false);
/** Opener for the Create team dialog (R81), mounted once in AppShell. */
export const openCreateTeam = () => setOpen(true);
export const createTeamOpen = open;
export const closeCreateTeam = () => setOpen(false);

/**
 * Create a team (R81): name, identifier (suggested from the name), color, description. Any workspace
 * member may (Cedar `team.create`) and becomes the team's owner. The dialog stays open while the request
 * runs and keeps what was typed if it is refused.
 */
export function CreateTeamDialog() {
  const s = useSession();
  const navigate = useNavigate();
  const create = useCreateTeam();
  const [form, setForm] = createStore<TeamForm>({ ...EMPTY });
  const [errors, setErrors] = createSignal<Errors>({});
  const [busy, setBusy] = createSignal(false);
  /** The key follows the name until the user types one (clearing it hands it back to the name). */
  let keyTyped = false;
  /** Bumped on every open: an answer meant for an earlier opening never touches the new form. */
  let round = 0;
  const els: Partial<Record<string, HTMLElement>> = {};
  const ids = { name: createUniqueId(), key: createUniqueId(), keyHint: createUniqueId() };
  const errIds = { name: createUniqueId(), key: createUniqueId() };
  // Same gate as the sidebar's "+": any member (Cedar `team.create`), never a guest.
  const allowed = () => s.can("team.create") && !s.readOnly();

  createEffect(
    on(open, (o) => {
      if (!o) return;
      round++;
      void loadTeamRules().catch(() => undefined); // warm the zod chunk while the user types
      keyTyped = false;
      setForm({ ...EMPTY });
      setErrors({});
      setBusy(false);
    }),
  );

  const edit = (field: keyof TeamForm, value: string) => {
    setForm(field, value);
    setErrors((e) => without(e, field));
  };
  const onName = (v: string) => {
    edit("name", v);
    if (!keyTyped) edit("key", keyFromName(v));
  };
  /** Typed key in capitals; mid IME conversion the text is kept as is (compositionend capitalizes it). */
  const onKey = (el: HTMLInputElement, composing: boolean) => {
    const key = composing ? el.value : upperInput(el);
    keyTyped = key !== "";
    edit("key", key);
  };
  const show = (e: Errors) => {
    setErrors(e);
    focusFirst(TEAM_FIELDS, e, els);
  };

  const submit = async (ev: Event) => {
    ev.preventDefault();
    if (busy() || !allowed()) return;
    const mine = round;
    const here = () => mine === round && open();
    setBusy(true);
    const r = await validateTeam({ ...form });
    if (!here()) return;
    if (!r.ok) {
      setBusy(false);
      return show(r.errors);
    }
    try {
      const team = await create.mutateAsync(r.data);
      toast.success(t("org.createTeam.created", team.name));
      if (prefs.sidebar.collapsedTeams.includes(team.id)) toggleTeam(team.id); // show it unfolded
      if (!here()) return; // closed meanwhile: the toast is enough
      setOpen(false);
      navigate(teamUrl(team.key));
    } catch (e) {
      const conflict = { field: "key", message: t("org.createTeam.keyTaken") };
      const shown =
        here() && refusal(e, { fields: TEAM_FIELDS, forbidden: t("org.createTeam.forbidden"), conflict });
      if (shown) show(shown);
      else failed(t("org.createTeam.failed"), e);
    } finally {
      if (mine === round) setBusy(false);
    }
  };

  return (
    <Dialog open={open()} onOpenChange={(o) => !o && setOpen(false)}>
      <DialogContent>
        <form onSubmit={submit} aria-busy={busy()} class="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{t("org.createTeam.title")}</DialogTitle>
            <DialogDescription>{t("org.createTeam.desc")}</DialogDescription>
          </DialogHeader>
          <FormField
            for={ids.name}
            label={t("org.createTeam.name")}
            errorId={errIds.name}
            error={errors().name}
          >
            <Input
              ref={(el) => (els.name = el)}
              id={ids.name}
              autofocus
              autocomplete="off"
              maxLength={200}
              placeholder={t("org.createTeam.namePlaceholder")}
              aria-invalid={errors().name ? true : undefined}
              aria-describedby={describedBy(errors().name && errIds.name)}
              value={form.name}
              onInput={(e) => onName(e.currentTarget.value)}
              onKeyDown={noImeSubmit}
            />
          </FormField>
          <FormField
            for={ids.key}
            label={t("org.createTeam.key")}
            hintId={ids.keyHint}
            hint={t("org.createTeam.keyHint", KEY_RE.test(form.key) ? form.key : "")}
            errorId={errIds.key}
            error={errors().key}
          >
            <Input
              ref={(el) => (els.key = el)}
              id={ids.key}
              class="w-40"
              autocomplete="off"
              autocapitalize="characters"
              spellcheck={false}
              maxLength={10}
              aria-invalid={errors().key ? true : undefined}
              aria-describedby={describedBy(ids.keyHint, errors().key && errIds.key)}
              value={form.key}
              onInput={(e) => onKey(e.currentTarget, e.isComposing)}
              onCompositionEnd={(e) => onKey(e.currentTarget, false)}
              onKeyDown={noImeSubmit}
            />
          </FormField>
          <ColorSwatches
            label={t("org.createTeam.color")}
            value={form.color}
            error={errors().color}
            register={(el) => (els.color = el)}
            onChange={(c) => edit("color", c)}
          />
          <DescriptionField
            label={t("org.createTeam.description")}
            placeholder={t("org.createTeam.descriptionPlaceholder")}
            value={form.description}
            error={errors().description}
            register={(el) => (els.description = el)}
            onInput={(v) => edit("description", v)}
          />
          <FormFooter
            busy={busy()}
            blocked={!allowed()}
            error={errors()["_form"] ?? (allowed() ? undefined : t("org.createTeam.forbidden"))}
            submit={t("org.createTeam.submit")}
            submitting={t("org.createTeam.submitting")}
            onCancel={() => setOpen(false)}
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}
