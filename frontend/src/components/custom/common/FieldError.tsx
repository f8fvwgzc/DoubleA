import { Show } from "solid-js";

/**
 * One field's validation message. Give the input `aria-describedby={id}` and `aria-invalid`.
 * `alert` is for form-level messages (`_form`): no field takes focus for them, so they are announced.
 */
export function FieldError(props: { id: string; message?: string; alert?: boolean }) {
  return (
    <Show when={props.message}>
      <p id={props.id} role={props.alert ? "alert" : undefined} class="text-xs text-destructive">
        {props.message}
      </p>
    </Show>
  );
}
