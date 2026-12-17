import { Show, type ParentProps } from "solid-js";
import { SettingsNav } from "./SettingsNav";

/**
 * Settings area frame (/settings, /members, /organization): sub-nav on the left (a row on top on narrow
 * screens), the cards on the right, top-aligned with the nav as in the reference design. The breadcrumb
 * names the page, so the heading is for screen readers only. Pages set their title with usePageMeta.
 */
export function SettingsLayout(props: ParentProps<{ title: string; description?: string }>) {
  return (
    <div class="mx-auto flex w-full max-w-6xl flex-col gap-6 px-4 py-6 md:flex-row md:gap-10 md:px-8 md:py-10">
      <SettingsNav />
      <div class="flex min-w-0 flex-1 flex-col gap-6">
        <div class="sr-only">
          <h1>{props.title}</h1>
          <Show when={props.description}>
            <p>{props.description}</p>
          </Show>
        </div>
        {props.children}
      </div>
    </div>
  );
}
