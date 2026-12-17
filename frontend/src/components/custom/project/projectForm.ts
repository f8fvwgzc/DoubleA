import type { ProjectCreate, ProjectStatus } from "~/api/types";
import { t } from "~/i18n";
import { DEFAULT_COLOR } from "../team/ColorSwatches";
import type { Checked, Errors } from "../team/formKit";

/* Create-project form state and checks. No zod here: the dialog lives in the eager app shell. */

/** Every ProjectStatus (types.gen.ts), in the order a project moves through them. */
export const PROJECT_STATUSES = [
  "backlog",
  "planned",
  "in_progress",
  "paused",
  "completed",
  "canceled",
] as const satisfies readonly ProjectStatus[];

export const EMPTY = {
  name: "",
  color: DEFAULT_COLOR,
  status: "planned" as ProjectStatus,
  start: "",
  target: "",
  description: "",
};
export type ProjectForm = typeof EMPTY;
/** Server field names in screen order: the first one with an error gets focus. */
export const PROJECT_FIELDS = [
  "name",
  "color",
  "status",
  "start_date",
  "target_date",
  "description",
] as const;

/** What the form sends: trimmed, empty dates and description as null. */
export const toBody = (f: ProjectForm): ProjectCreate => ({
  name: f.name.trim(),
  color: f.color,
  status: f.status,
  start_date: f.start || null,
  target_date: f.target || null,
  description: f.description.trim() || null,
});

/** A target before the start (both "yyyy-mm-dd", so they compare as strings). */
const datesWrong = (b: ProjectCreate): Errors =>
  b.start_date && b.target_date && b.target_date < b.start_date
    ? { target_date: t("org.createProject.targetBeforeStart") }
    : {};

/* zod (~25 KB) loads on the dialog's first open, not with the app shell. */
export const loadProjectRules = () => import("./projectRules");

export async function validateProject(f: ProjectForm): Promise<Checked<ProjectCreate>> {
  const body = toBody(f);
  const loaded = await loadProjectRules().catch(() => null);
  // zod chunk unreachable (offline, or gone after a deploy): keep the rule that matters.
  const r: Checked<ProjectCreate> = loaded
    ? loaded.checkProject(body)
    : body.name
      ? { ok: true, data: body }
      : { ok: false, errors: { name: t("org.createProject.nameRequired") } };
  // Dates are checked here, not in zod, so a wrong order shows together with the other errors.
  const dates = datesWrong(body);
  if (!Object.keys(dates).length) return r;
  return { ok: false, errors: { ...dates, ...(r.ok ? {} : r.errors) } };
}
