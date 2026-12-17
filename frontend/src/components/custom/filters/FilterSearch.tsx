import { createUniqueId } from "solid-js";
import { Search } from "lucide-solid";
import { t } from "~/i18n";

/**
 * The text part of the filter: matches an issue's ID, title or description as you type. Escape clears it (or, when
 * empty, leaves the field). Typing never fires board hotkeys: they skip inputs.
 */
export function FilterSearch(props: { value: string; onInput: (q: string) => void }) {
  const id = createUniqueId();
  const onKeyDown = (e: KeyboardEvent & { currentTarget: HTMLInputElement }) => {
    if (e.key !== "Escape" || e.isComposing) return;
    e.preventDefault();
    if (e.currentTarget.value) props.onInput("");
    else e.currentTarget.blur();
  };
  return (
    <div class="relative flex items-center">
      <label for={id} class="sr-only">
        {t("filters.searchLabel")}
      </label>
      <Search aria-hidden="true" class="pointer-events-none absolute left-2 size-3.5 text-muted-foreground" />
      <input
        id={id}
        type="search"
        autocomplete="off"
        spellcheck={false}
        placeholder={t("filters.search")}
        value={props.value}
        onInput={(e) => props.onInput(e.currentTarget.value)}
        onKeyDown={onKeyDown}
        class="h-7 w-36 rounded-md border border-transparent bg-transparent pr-2 pl-7 text-xs transition-[width,border-color] outline-none placeholder:text-muted-foreground hover:border-input focus:w-56 focus:border-input focus-visible:ring-2 focus-visible:ring-ring/50 [&::-webkit-search-cancel-button]:hidden"
      />
    </div>
  );
}
