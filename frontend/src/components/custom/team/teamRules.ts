import { string } from "zod";
import { zTeamCreate } from "~/api/gen/zod.gen";
import type { TeamCreate } from "~/api/types";
import { t } from "~/i18n";
import { check } from "~/lib/form";
import { KEY_RE } from "./teamForm";

/*
 * Create-team rules on top of the OpenAPI schema (R81), with messages in the UI language. Loaded with
 * `import()` on first open of the dialog. Import zod by name only: a namespace object kept alive (for
 * example `await import("zod")`) pulls in all 60+ zod locales.
 */
export function checkTeam(values: TeamCreate) {
  const schema = zTeamCreate.extend({
    name: string().trim().min(1, t("org.createTeam.nameRequired")).max(200, t("org.createTeam.nameTooLong")),
    key: string()
      .trim()
      .min(1, t("org.createTeam.keyRequired"))
      .regex(KEY_RE, t("org.createTeam.keyInvalid")),
  });
  return check(schema, values);
}
