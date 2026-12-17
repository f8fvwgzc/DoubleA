import { ApiError } from "~/api/client";

/* Small helpers shared by the Create team / Create project dialogs (R81). No zod here: both dialogs
 * are mounted in the eager app shell, and their zod rules load on first open. */

export type Errors = Record<string, string>;
export type Checked<T> = { ok: true; data: T } | { ok: false; errors: Errors };

/** `aria-describedby` from the ids that apply ("hint err"), or nothing. */
export const describedBy = (...ids: (string | false | null | undefined)[]) =>
  ids.filter(Boolean).join(" ") || undefined;

/**
 * Enter that confirms an IME conversion (Japanese input) must not submit the form. Safari reports it
 * after compositionend, so `isComposing` is false there: keyCode 229 catches it.
 */
export const isImeEnter = (e: KeyboardEvent) => e.key === "Enter" && (e.isComposing || e.keyCode === 229);
/** onKeyDown of a text input: Enter submits the form, except the one that confirms an IME conversion. */
export const noImeSubmit = (e: KeyboardEvent) => isImeEnter(e) && e.preventDefault();

/**
 * The input's text in ASCII capitals (full-width "ａｂ" → "AB"), keeping the caret where it was. Call it
 * outside IME composition only: rewriting the text mid-conversion would break the conversion.
 */
export function upperInput(el: HTMLInputElement): string {
  const up = el.value.normalize("NFKC").toUpperCase();
  if (up === el.value) return up;
  const [start, end] = [el.selectionStart, el.selectionEnd];
  el.value = up;
  el.setSelectionRange(start, end);
  return up;
}

/**
 * Focus the first field with an error, in screen order, so its message is read out (a click leaves focus
 * on the button). A registered box (color radio group, Select) focuses its control inside.
 */
export function focusFirst(
  order: readonly string[],
  errors: Errors,
  els: Partial<Record<string, HTMLElement>>,
) {
  const el = order.map((f) => (errors[f] ? els[f] : undefined)).find(Boolean);
  if (!el || el.matches("input, textarea, select, button")) return el?.focus();
  // Two lookups: a selector list matches in document order, so the checked swatch must be asked for alone.
  (el.querySelector<HTMLElement>("input:checked") ?? el.querySelector<HTMLElement>("button, input"))?.focus();
}

/** Without one error removed (the user is fixing that field). */
export function without(errors: Errors, field: string): Errors {
  if (!(field in errors)) return errors;
  const next = { ...errors };
  delete next[field];
  return next;
}

type Refusal = {
  /** Fields the form shows: a 422 on any other field goes to "_form". */
  fields: readonly string[];
  /** Shown for a 403, in the UI language. */
  forbidden: string;
  /** A 409 lands on this field with this message (the team key already used). */
  conflict?: { field: string; message: string };
};

/**
 * Field errors for a refused create, or null when the error belongs in a toast (network, 5xx, 404, …).
 * 422 → the server's per-field messages; 403 → one translated line; 409 → the conflicting field.
 */
export function refusal(e: unknown, r: Refusal): Errors | null {
  if (!(e instanceof ApiError)) return null;
  if (e.status === 403) return { _form: r.forbidden };
  if (e.status === 409 && r.conflict) return { [r.conflict.field]: r.conflict.message };
  const entries = Object.entries(e.fields);
  if (e.status !== 422 || !entries.length) return null;
  const out: Errors = {};
  for (const [k, msg] of entries) out[r.fields.includes(k) ? k : "_form"] ??= msg;
  return out;
}
