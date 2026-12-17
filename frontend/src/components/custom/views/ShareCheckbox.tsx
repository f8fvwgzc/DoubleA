import { createUniqueId } from "solid-js";
import { t } from "~/i18n";

/**
 * "Share with workspace": everyone in the workspace sees the view; otherwise only its owner. A native
 * checkbox shows focus with an outline (Safari paints no box-shadow ring on it).
 */
export function ShareCheckbox(props: { checked: boolean; onChange: (on: boolean) => void }) {
  const id = createUniqueId();
  const hint = createUniqueId();
  return (
    <div class="flex items-start gap-2.5">
      <input
        id={id}
        type="checkbox"
        class="mt-0.5 size-4 shrink-0 cursor-pointer rounded accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        aria-describedby={hint}
        checked={props.checked}
        onChange={(e) => props.onChange(e.currentTarget.checked)}
      />
      <div class="flex flex-col gap-1">
        <label for={id} class="cursor-pointer text-sm leading-none font-medium select-none">
          {t("views.dialog.share")}
        </label>
        <p id={hint} class="text-xs text-muted-foreground">
          {t("views.dialog.shareHint")}
        </p>
      </div>
    </div>
  );
}
