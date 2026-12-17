import { Show } from "solid-js";
import { cn } from "~/lib/utils";

/** The DoubleA mark: two "A" strokes joined by one crossbar. Inverts with the theme. */
export function BrandMark(props: { class?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" class={cn("size-6 shrink-0", props.class)}>
      <rect width="24" height="24" rx="6" class="fill-foreground" />
      <path
        d="M5 17.5 9.5 6.5 14 17.5M10 17.5l4.5-11 4.5 11M6.9 13h10.2"
        fill="none"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        class="stroke-background"
      />
    </svg>
  );
}

/** Mark + wordmark, for the sign-in page and other chrome. `wordmark={false}` shows the mark only. */
export function Brand(props: { class?: string; wordmark?: boolean }) {
  return (
    <span class={cn("inline-flex items-center gap-2 select-none", props.class)}>
      <BrandMark />
      <Show when={props.wordmark !== false}>
        <span class="text-[15px] font-semibold tracking-tight">DoubleA</span>
      </Show>
    </span>
  );
}
