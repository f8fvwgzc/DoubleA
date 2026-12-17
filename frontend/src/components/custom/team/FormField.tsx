import { Show, type ParentProps } from "solid-js";
import { Label } from "~/components/ui/input";
import { cn } from "~/lib/utils";
import { FieldError } from "../common/FieldError";

/**
 * Label, control, hint and error of one form field. The control (children) carries `id={props.for}`,
 * `aria-invalid` and `aria-describedby` with `hintId` / `errorId`.
 */
export function FormField(
  props: ParentProps<{
    for: string;
    label: string;
    errorId: string;
    error?: string;
    hintId?: string;
    hint?: string;
    class?: string;
  }>,
) {
  return (
    <div class={cn("flex min-w-0 flex-col gap-1.5", props.class)}>
      <Label for={props.for}>{props.label}</Label>
      {props.children}
      <Show when={props.hint}>
        <p id={props.hintId} class="text-xs text-muted-foreground">
          {props.hint}
        </p>
      </Show>
      <FieldError id={props.errorId} message={props.error} />
    </div>
  );
}
