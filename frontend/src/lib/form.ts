import { createEffect, createRoot } from "solid-js";
import * as z from "zod";
import en from "zod/v4/locales/en.js";
import ja from "zod/v4/locales/ja.js";
import { ApiError } from "~/api/client";
import { reason } from "~/api/mutations/feedback";
import { prefs } from "~/stores/prefs";

/*
 * Form validation with zod (R63). Schemas come from OpenAPI (`~/api/gen/zod.gen`, e.g. zIssueCreate),
 * extended with client-only rules where needed. zod is ~25 KB gzip: import this module only from
 * lazy routes or dialogs, or with `await import("~/lib/form")` at submit time, never from the entry chunk.
 */

// zod's own messages follow the UI language.
createRoot(() => createEffect(() => z.config(prefs.lang === "ja" ? ja() : en())));

/** Field path ("title", "address.city") → first message. "_form" holds errors not tied to a field. */
export type FieldErrors = Record<string, string>;
export type Checked<T> = { ok: true; data: T } | { ok: false; errors: FieldErrors };

/** Validate values. On success `data` is the schema's output: defaults filled, strings trimmed, etc. */
export function check<S extends z.ZodType>(schema: S, values: z.input<S>): Checked<z.output<S>> {
  const r = schema.safeParse(values);
  if (r.success) return { ok: true, data: r.data };
  const errors: FieldErrors = {};
  for (const issue of r.error.issues) errors[issue.path.join(".") || "_form"] ??= issue.message;
  return { ok: false, errors };
}

/**
 * Errors from a failed request: a 422's per-field messages, otherwise why it failed under "_form", in the
 * UI language (network, session, access and server errors never show raw English client/server text).
 */
export function serverErrors(e: unknown): FieldErrors {
  if (e instanceof ApiError && Object.keys(e.fields).length) return e.fields;
  return { _form: reason(e) };
}
