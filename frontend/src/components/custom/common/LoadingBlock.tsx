import type { ParentProps } from "solid-js";
import { t } from "~/i18n";

/**
 * A loading placeholder that screen readers hear too: `aria-busy` and a hidden "Loading…", around the
 * skeleton shapes it is given (the shapes themselves are decoration).
 */
export function LoadingBlock(props: ParentProps<{ class?: string }>) {
  return (
    <div aria-busy="true" class={props.class}>
      <span class="sr-only">{t("routes.loading")}</span>
      {props.children}
    </div>
  );
}
