import { ApiError } from "~/api/client";
import { zLoginIn } from "~/api/gen/zod.gen";
import { reason } from "~/api/mutations/feedback";
import { t } from "~/i18n";
import * as z from "zod";
import type { FieldErrors } from "~/lib/form";

export { check } from "~/lib/form";

/*
 * Sign-in / sign-up rules on top of the OpenAPI schema (R63). Built per submit so the messages follow
 * the current language. Loaded with `import()` on first focus/submit, so zod never delays the sign-in screen.
 */
const email = () =>
  z.email({ error: (iss) => (iss.input ? t("auth.errors.emailInvalid") : t("auth.errors.emailRequired")) });

export const signInSchema = () =>
  zLoginIn.extend({
    email: email(),
    password: z.string().min(1, { error: t("auth.errors.passwordRequired") }),
  });

export const signUpSchema = () => z.object({ email: email() });

/**
 * A failed login as form errors, in the UI language: honest but unspecific for credentials, actionable
 * otherwise. Server text only as 422 field messages or where `reason()` allows it.
 */
export function loginErrors(e: unknown): FieldErrors {
  const status = e instanceof ApiError ? e.status : undefined;
  if (status === 401) return { _form: t("auth.errors.badCredentials") };
  if (status === 403) return { _form: t("auth.errors.noRole") };
  if (status === 429) return { _form: t("auth.errors.rateLimited") };
  if (status && status >= 500) return { _form: t("auth.errors.server") };
  if (e instanceof TypeError || (e instanceof ApiError && !status))
    return { _form: t("auth.errors.network") };
  const fields = e instanceof ApiError ? e.fields : {};
  return fields.email || fields.password ? fields : { _form: reason(e) };
}
