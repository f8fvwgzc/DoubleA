import { string } from "zod";
import { zProjectCreate } from "~/api/gen/zod.gen";
import type { ProjectCreate } from "~/api/types";
import { t } from "~/i18n";
import { check } from "~/lib/form";

/*
 * Create-project rules on top of the OpenAPI schema (R81), with messages in the UI language. Loaded with
 * `import()` on first open of the dialog. Import zod by name only: a namespace object kept alive (for
 * example `await import("zod")`) pulls in all 60+ zod locales.
 */
export function checkProject(values: ProjectCreate) {
  const schema = zProjectCreate.extend({
    name: string()
      .trim()
      .min(1, t("org.createProject.nameRequired"))
      .max(200, t("org.createProject.nameTooLong")),
  });
  return check(schema, values);
}
