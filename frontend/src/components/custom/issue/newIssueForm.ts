import { ApiError } from "~/api/client";
import { reason } from "~/api/mutations/feedback";
import type { IssueCreate } from "~/api/types";
import { t } from "~/i18n";

/*
 * New-issue form state and checks. No zod here: NewIssueDialog lives in the eager app shell.
 * No status field: every issue starts in Backlog (R85).
 */

export const EMPTY = {
  title: "",
  description: "",
  projectId: "",
  priority: 0,
  assignee: "",
};
export type Form = typeof EMPTY;

/** The form again from a body the server refused, so nothing typed is lost. */
export const fromBody = (b: IssueCreate): Form => ({
  title: b.title,
  description: b.description ?? "",
  projectId: b.project_id,
  priority: b.priority ?? 0,
  assignee: b.assignee_id ?? "",
});

/** Why the server refused: a 422's messages on the title / project, anything else as one line. */
export const fromServer = (e: unknown): Record<string, string> => {
  const f = e instanceof ApiError ? e.fields : {};
  return f.title || f.project_id ? f : { _form: reason(e) };
};

/* zod (~25 KB) loads on the dialog's first open, not with the app shell. */
export const loadForm = () => import("./issueRules");

type Result = { ok: true; data: IssueCreate } | { ok: false; errors: Record<string, string> };

export async function validate(values: IssueCreate): Promise<Result> {
  const loaded = await loadForm().catch(() => null);
  if (!loaded) {
    // zod chunk unreachable (offline, or gone after a deploy): keep the two rules that matter.
    const title = values.title.trim();
    if (!title) return { ok: false, errors: { title: t("issues.new.titleRequired") } };
    if (!values.project_id) return { ok: false, errors: { project_id: t("issues.new.projectRequired") } };
    return { ok: true, data: { ...values, title } };
  }
  return loaded.checkIssue(values);
}
