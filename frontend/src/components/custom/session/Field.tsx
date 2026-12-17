import { splitProps, type JSX } from "solid-js";
import { Input, Label } from "~/components/ui/input";
import { FieldError } from "../common/FieldError";

/** Label, input and its validation message, wired for screen readers (aria-invalid + aria-describedby). */
export function Field(
  props: Omit<JSX.InputHTMLAttributes<HTMLInputElement>, "id"> & {
    id: string;
    label: string;
    error?: string;
  },
) {
  const [local, rest] = splitProps(props, ["id", "label", "error"]);
  const errorId = () => `${local.id}-error`;
  return (
    <div class="flex flex-col gap-1.5">
      <Label for={local.id}>{local.label}</Label>
      <Input
        id={local.id}
        aria-invalid={local.error ? true : undefined}
        aria-describedby={local.error ? errorId() : undefined}
        class="aria-invalid:border-destructive aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40"
        {...rest}
      />
      <FieldError id={errorId()} message={local.error} />
    </div>
  );
}
