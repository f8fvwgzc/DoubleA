import { useNavigate } from "@solidjs/router";
import { createEffect, createSignal, createUniqueId, on } from "solid-js";
import { createStore } from "solid-js/store";
import { failed } from "~/api/mutations/feedback";
import { useCreateProject } from "~/api/mutations/projects";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "~/components/ui/dialog";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import { projectUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { prefs, toggleTeam } from "~/stores/prefs";
import { toast } from "~/stores/toast";
import { ColorSwatches } from "../team/ColorSwatches";
import { describedBy, focusFirst, noImeSubmit, refusal, without, type Errors } from "../team/formKit";
import { FormField } from "../team/FormField";
import { DescriptionField, FormFooter } from "../team/FormParts";
import { ProjectPlanFields } from "./ProjectPlanFields";
import { EMPTY, loadProjectRules, PROJECT_FIELDS, validateProject, type ProjectForm } from "./projectForm";

const [teamId, setTeamId] = createSignal<string | null>(null);
/** Opener for the Create project dialog (R81) for one team, mounted once in AppShell. */
export const openCreateProject = (team: string) => setTeamId(team);
export const createProjectTeam = teamId;
export const closeCreateProject = () => setTeamId(null);

/** Form field → the server field its errors come under. */
const FIELD_OF: Record<keyof ProjectForm, string> = {
  name: "name",
  color: "color",
  status: "status",
  start: "start_date",
  target: "target_date",
  description: "description",
};

/**
 * Create a project in one team (R81): name, color, status, start / target date, description. Allowed for
 * the team's owner or a workspace admin (Cedar `project.create`), never for guests. Stays open while the
 * request runs and keeps what was typed if it is refused.
 */
export function CreateProjectDialog() {
  const s = useSession();
  const l = useLookup();
  const navigate = useNavigate();
  const create = useCreateProject();
  const [form, setForm] = createStore<ProjectForm>({ ...EMPTY });
  const [errors, setErrors] = createSignal<Errors>({});
  const [busy, setBusy] = createSignal(false);
  let round = 0;
  const els: Partial<Record<string, HTMLElement>> = {};
  const ids = { name: createUniqueId(), nameErr: createUniqueId() };
  const team = () => l.team(teamId());
  // Same gate as the sidebar's "+" (Cedar member-project-create): any workspace member, never a guest.
  const allowed = () => !!team() && !s.readOnly();
  const blocked = () =>
    !team() ? t("org.createProject.noTeam") : allowed() ? undefined : t("org.createProject.forbidden");

  createEffect(
    on(teamId, (id) => {
      round++;
      if (!id) return;
      void loadProjectRules().catch(() => undefined); // warm the zod chunk while the user types
      setForm({ ...EMPTY });
      setErrors({});
      setBusy(false);
    }),
  );

  const edit = <K extends keyof ProjectForm>(field: K, value: ProjectForm[K]) => {
    setForm(field, value as never);
    // A wrong date order is reported on the target date: changing the start clears it too.
    setErrors((e) => without(field === "start" ? without(e, "target_date") : e, FIELD_OF[field]));
  };
  const show = (e: Errors) => {
    setErrors(e);
    focusFirst(PROJECT_FIELDS, e, els);
  };

  const submit = async (ev: Event) => {
    ev.preventDefault();
    const tm = team();
    if (busy() || !tm || !allowed()) return;
    const mine = round;
    const here = () => mine === round && teamId() !== null;
    setBusy(true);
    const r = await validateProject({ ...form });
    if (!here()) return;
    if (!r.ok) {
      setBusy(false);
      return show(r.errors);
    }
    try {
      const project = await create.mutateAsync({ teamId: tm.id, body: r.data });
      toast.success(t("org.createProject.created", project.name));
      // A folded team would hide its new project in the sidebar.
      if (prefs.sidebar.collapsedTeams.includes(tm.id)) toggleTeam(tm.id);
      if (!here()) return; // closed meanwhile: the toast is enough
      setTeamId(null);
      navigate(projectUrl(project));
    } catch (e) {
      const shown =
        here() && refusal(e, { fields: PROJECT_FIELDS, forbidden: t("org.createProject.forbidden") });
      if (shown) show(shown);
      else failed(t("org.createProject.failed"), e);
    } finally {
      if (mine === round) setBusy(false);
    }
  };

  return (
    <Dialog open={teamId() !== null} onOpenChange={(o) => !o && setTeamId(null)}>
      <DialogContent class="sm:max-w-xl">
        <form onSubmit={submit} aria-busy={busy()} class="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>
              {team() ? t("org.createProject.title", team()!.name) : t("org.createProject.titleNoTeam")}
            </DialogTitle>
          </DialogHeader>
          <FormField
            for={ids.name}
            label={t("org.createProject.name")}
            errorId={ids.nameErr}
            error={errors().name}
          >
            <Input
              ref={(el) => (els.name = el)}
              id={ids.name}
              autofocus
              autocomplete="off"
              maxLength={200}
              placeholder={t("org.createProject.namePlaceholder")}
              aria-invalid={errors().name ? true : undefined}
              aria-describedby={describedBy(errors().name && ids.nameErr)}
              value={form.name}
              onInput={(e) => edit("name", e.currentTarget.value)}
              onKeyDown={noImeSubmit}
            />
          </FormField>
          <ColorSwatches
            label={t("org.createProject.color")}
            value={form.color}
            error={errors().color}
            register={(el) => (els.color = el)}
            onChange={(c) => edit("color", c)}
          />
          <div class="grid gap-4 sm:grid-cols-3">
            <ProjectPlanFields form={form} errors={errors()} els={els} onChange={edit} />
          </div>
          <DescriptionField
            label={t("org.createProject.description")}
            placeholder={t("org.createProject.descriptionPlaceholder")}
            value={form.description}
            error={errors().description}
            register={(el) => (els.description = el)}
            onInput={(v) => edit("description", v)}
          />
          <FormFooter
            busy={busy()}
            blocked={!allowed()}
            error={errors()["_form"] ?? blocked()}
            submit={t("org.createProject.submit")}
            submitting={t("org.createProject.submitting")}
            onCancel={() => setTeamId(null)}
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}
