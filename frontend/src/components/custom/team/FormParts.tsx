import { LoaderCircle } from "lucide-solid";
import { createUniqueId, Show } from "solid-js";
import { Button } from "~/components/ui/button";
import { DialogFooter } from "~/components/ui/dialog";
import { Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { isSubmitKey } from "~/lib/hotkeys";
import { FieldError } from "../common/FieldError";
import { describedBy } from "./formKit";
import { FormField } from "./FormField";

/** Optional description of a new team or project. ⌘/Ctrl+Enter submits (plain Enter is a new line). */
export function DescriptionField(props: {
  label: string;
  placeholder: string;
  value: string;
  error?: string;
  register: (el: HTMLTextAreaElement) => void;
  onInput: (value: string) => void;
}) {
  const id = createUniqueId();
  const errId = createUniqueId();
  return (
    <FormField for={id} label={props.label} errorId={errId} error={props.error}>
      <Textarea
        ref={(el) => props.register(el)}
        id={id}
        rows={3}
        placeholder={props.placeholder}
        aria-invalid={props.error ? true : undefined}
        aria-describedby={describedBy(props.error && errId)}
        value={props.value}
        onInput={(e) => props.onInput(e.currentTarget.value)}
        onKeyDown={(e) => isSubmitKey(e) && e.currentTarget.form?.requestSubmit()}
      />
    </FormField>
  );
}

/**
 * The form's own error (403, a field it doesn't show), announced when it appears; then Cancel and the
 * submit button. While `busy` or `blocked` the button stays focusable but inert (aria-disabled), so focus
 * never drops out of the dialog.
 */
export function FormFooter(props: {
  busy: boolean;
  blocked: boolean;
  error?: string;
  submit: string;
  submitting: string;
  onCancel: () => void;
}) {
  const errId = createUniqueId();
  return (
    <>
      <Show when={props.error}>
        <div role="alert">
          <FieldError id={errId} message={props.error} />
        </div>
      </Show>
      <DialogFooter>
        <Button variant="outline" onClick={() => props.onCancel()}>
          {t("common.cancel")}
        </Button>
        <Button
          type="submit"
          aria-disabled={props.busy || props.blocked ? true : undefined}
          class="aria-disabled:pointer-events-none aria-disabled:opacity-50"
        >
          <Show when={props.busy}>
            <LoaderCircle aria-hidden="true" class="animate-spin motion-reduce:animate-none" />
          </Show>
          {props.busy ? props.submitting : props.submit}
        </Button>
      </DialogFooter>
    </>
  );
}
