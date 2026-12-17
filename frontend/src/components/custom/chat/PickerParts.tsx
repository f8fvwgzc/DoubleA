import type { ParentProps } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { RefreshCw } from "lucide-solid";
import { t } from "~/i18n";

/** Shared look of a row in the composer's picker menus (Kobalte items the ui/ dropdown lacks). */
export const pickerItem =
  "relative flex cursor-default items-center gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-accent data-[expanded]:bg-accent data-[disabled]:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0";

/** A muted line in a picker menu: loading, empty, a limit reached. */
export function MenuNote(props: ParentProps) {
  return <p class="px-2 py-1.5 text-xs text-muted-foreground">{props.children}</p>;
}

/**
 * A list that failed to load: the message, then a Retry item that keeps the menu open (it reads "Loading…"
 * while the retry runs). The item also carries the message as its description, so a screen reader moving
 * through the items hears it.
 */
export function MenuLoadFailed(props: { text: string; onRetry: () => void; busy?: boolean }) {
  return (
    <>
      <MenuNote>{props.text}</MenuNote>
      {/* Not disabled while busy: a disabled item drops the keyboard focus out of the menu. */}
      <DM.Item class={pickerItem} closeOnSelect={false} onSelect={() => !props.busy && props.onRetry()}>
        <RefreshCw class="text-muted-foreground" />
        <DM.ItemLabel>{props.busy ? t("common.loading") : t("common.retry")}</DM.ItemLabel>
        <DM.ItemDescription class="sr-only">{props.text}</DM.ItemDescription>
      </DM.Item>
    </>
  );
}
