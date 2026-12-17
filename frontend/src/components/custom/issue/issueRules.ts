import * as z from "zod";
import { zIssueCreate } from "~/api/gen/zod.gen";
import type { IssueCreate } from "~/api/types";
import { t } from "~/i18n";
import { check } from "~/lib/form";

/*
 * New-issue rules on top of the OpenAPI schema (R63). Loaded with `import()` on first open of the dialog,
 * which lives in the eager app shell. Import zod by name only: a namespace object kept alive (for
 * example `await import("zod")`) pulls in all 60+ zod locales.
 */
export function checkIssue(values: IssueCreate) {
  const schema = zIssueCreate.extend({
    project_id: z.uuid(t("issues.new.projectRequired")),
    title: z.string().trim().min(1, t("issues.new.titleRequired")).max(500, t("issues.new.titleTooLong")),
  });
  return check(schema, values);
}
