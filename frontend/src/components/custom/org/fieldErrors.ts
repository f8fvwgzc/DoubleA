import { createSignal } from "solid-js";
import { reason } from "~/api/mutations/feedback";
import { serverErrors, type FieldErrors } from "~/lib/form";

/** Red border on inputs marked aria-invalid (the ui/input port has no invalid style of its own). */
export const INVALID = "aria-invalid:border-destructive aria-invalid:ring-destructive/20";

/** Key for messages not tied to a field (see ~/lib/form). */
const FORM = "_form";

/**
 * Error messages for one form, by field: zod's (client) and a 422's (server). "_form" holds the rest.
 * Typing in a field clears its message. Imports zod (via ~/lib/form): use from lazy routes only.
 * Inputs: `aria-invalid={!!e.of("x")}` and `aria-describedby={e.id("x")}` next to `<FieldError id=… />`.
 */
export function createFieldErrors<F extends string>(prefix: string, fields: readonly F[]) {
  const [all, setAll] = createSignal<Partial<FieldErrors>>({});
  const of = (k: string) => all()[k];
  return {
    of,
    /** The message element's id, only while there is a message (for aria-describedby). */
    id: (k: string) => (of(k) ? `${prefix}-${k}-error` : undefined),
    msgId: (k: string) => `${prefix}-${k}-error`,
    show: (e: FieldErrors) => setAll(e),
    clear: (k: string) => setAll((e) => ({ ...e, [k]: undefined, [FORM]: undefined })),
    reset: () => setAll({}),
    /** The first field (in `fields` order) with a message: focus it after a failed submit. */
    first: () => fields.find((f) => of(f)),
    /**
     * A failed request: its 422 messages on their fields, otherwise why it failed, in the UI language,
     * under "_form" (never a raw network/server message).
     */
    fail: (err: unknown) => {
      const s = serverErrors(err);
      setAll(fields.some((f) => s[f]) ? s : { [FORM]: reason(err) });
    },
  };
}
