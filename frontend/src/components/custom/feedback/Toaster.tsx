import { createEffect, createMemo, createSignal, For, on, onCleanup } from "solid-js";
import { t } from "~/i18n";
import { toasts } from "~/stores/toast";
import { ToastItem } from "./ToastItem";

const sameIds = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => v === b[i]);

/**
 * Bottom-right toast stack (at most 4, newest at the bottom), sonner-style. Countdowns pause while the
 * pointer or focus is on the stack, or the tab is hidden. Screen readers hear toasts via ToastAnnouncer.
 * `data-kb-top-layer`: an open app dialog doesn't treat a click or focus here as leaving it, nor hide it.
 */
export function Toaster() {
  // Keyed by id, so a toast replaced in place (loading → success) keeps its element and doesn't re-enter.
  const ids = createMemo(() => toasts().map((x) => x.id), [], { equals: sameIds });
  const [hover, setHover] = createSignal(false);
  const [focus, setFocus] = createSignal(false);
  const [hidden, setHidden] = createSignal(document.visibilityState === "hidden");
  const onVisibility = () => setHidden(document.visibilityState === "hidden");
  document.addEventListener("visibilitychange", onVisibility);
  onCleanup(() => document.removeEventListener("visibilitychange", onVisibility));
  let el: HTMLDivElement | undefined;
  // A toast removed while it has focus (closed, or pushed out past 4) reports no focusout (Firefox, and
  // Solid's delegated handler never sees a detached node): check again whenever the list changes.
  // Likewise one removed under the pointer never reports leaving: reset that once the stack is empty.
  createEffect(
    on(ids, (list) => {
      setFocus(!!el?.contains(document.activeElement));
      if (!list.length) setHover(false);
    }),
  );
  const paused = () => hover() || focus() || hidden();

  return (
    <div
      ref={(x) => (el = x)}
      data-kb-top-layer=""
      class="pointer-events-none fixed inset-x-4 bottom-[max(1rem,env(safe-area-inset-bottom))] z-[100] sm:left-auto sm:w-[22rem]"
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      onFocusIn={() => setFocus(true)}
      onFocusOut={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocus(false);
      }}
    >
      <section aria-label={t("common.notifications")}>
        <ol class="flex flex-col gap-2">
          <For each={ids()}>{(id) => <ToastItem id={id} paused={paused()} />}</For>
        </ol>
      </section>
    </div>
  );
}
