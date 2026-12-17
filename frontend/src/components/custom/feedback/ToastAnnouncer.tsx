import { createEffect, createSignal, For, Show, type Accessor } from "solid-js";
import { toasts, type Toast } from "~/stores/toast";

const KEEP_MS = 7000;

/**
 * What screen readers hear for toasts: two logs that are always in the page, assertive for errors and
 * polite for the rest, so the visible stack stays a plain list with one announcement per toast. A new
 * toast, or new content under the same id (toast.promise), is added as a line and removed a little later
 * (the react-aria LiveAnnouncer pattern). `data-live-announcer`: an open modal dialog keeps it audible.
 */
export function ToastAnnouncer() {
  const [polite, setPolite] = createSignal<Toast[]>([]);
  const [assertive, setAssertive] = createSignal<Toast[]>([]);
  let seen = new Set<Toast>();
  createEffect(() => {
    const list = toasts();
    for (const x of list) {
      if (seen.has(x)) continue;
      const set = x.kind === "error" ? setAssertive : setPolite;
      set((l) => [...l, x]);
      setTimeout(() => set((l) => l.filter((y) => y !== x)), KEEP_MS);
    }
    seen = new Set(list);
  });
  return (
    <div class="sr-only" data-live-announcer="true">
      <Log lines={assertive} live="assertive" />
      <Log lines={polite} live="polite" />
    </div>
  );
}

function Log(props: { lines: Accessor<Toast[]>; live: "polite" | "assertive" }) {
  return (
    <div role="log" aria-live={props.live} aria-relevant="additions">
      <For each={props.lines()}>
        {(x) => (
          <div>
            <p>{x.text}</p>
            <Show when={x.description}>
              <p>{x.description}</p>
            </Show>
          </div>
        )}
      </For>
    </div>
  );
}
