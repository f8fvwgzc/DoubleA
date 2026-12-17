import { createEffect, createSignal, For, Match, onCleanup, Show, Switch } from "solid-js";
import { CircleAlert, LoaderCircle, Paperclip, Plus, X } from "lucide-solid";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { MAX_ATTACHMENTS, MAX_LABEL, type Attachments, type State, type Upload } from "./attachments";

export { createAttachments, type Attachments, type Upload } from "./attachments";

/** The "+" button: a hidden multi-file input. */
export function AttachButton(props: { onFiles: (files: File[]) => void; disabled?: boolean }) {
  let input: HTMLInputElement | undefined;
  return (
    <>
      <input
        ref={(el) => (input = el)}
        type="file"
        multiple
        hidden
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          const files = Array.from(e.currentTarget.files ?? []);
          e.currentTarget.value = ""; // picking the same file again fires change again
          if (files.length) props.onFiles(files);
        }}
      />
      <button
        type="button"
        aria-label={t("composer.attach.add")}
        title={t("composer.attach.add")}
        disabled={props.disabled}
        onClick={() => input?.click()}
        class="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50"
      >
        <Plus class="size-4" />
      </button>
    </>
  );
}

/** What a chip's state means, in words; empty once the file is attached. */
const STATUS: Record<State, () => string> = {
  uploading: () => t("composer.attach.uploading"),
  done: () => "",
  unavailable: () => t("composer.attach.unavailable"),
  failed: () => t("composer.attach.failed"),
  tooBig: () => t("composer.attach.tooBig", MAX_LABEL),
  tooMany: () => t("composer.attach.tooMany", MAX_ATTACHMENTS),
};
const status = (u: Upload) => STATUS[u.state]();

const notSent = (u: Upload) => u.state !== "uploading" && u.state !== "done";

/**
 * A polite announcement each time a file turns out not to be sent ("report.pdf: The upload failed…").
 * Set a beat after the change: text put in a live region in the frame it is inserted is often not read.
 */
function useNotSentAnnouncer(items: () => Upload[]) {
  const [said, setSaid] = createSignal("");
  let seen = new Map<string, State>();
  let pending: string[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  createEffect(() => {
    const next = new Map<string, State>();
    for (const u of items()) {
      if (notSent(u) && seen.get(u.uid) !== u.state) pending.push(`${u.file.name}: ${status(u)}`);
      next.set(u.uid, u.state);
    }
    seen = next;
    if (!pending.length) return;
    clearTimeout(timer);
    timer = setTimeout(() => {
      setSaid(pending.join(" "));
      pending = [];
    }, 150);
  });
  onCleanup(() => clearTimeout(timer));
  return said;
}

/**
 * Picked files above the textarea; each one can be removed. A file that is not sent is crossed out, says
 * why in words for screen readers (and in its tooltip), and is announced once when that happens.
 */
export function AttachChips(props: { att: Attachments }) {
  const said = useNotSentAnnouncer(props.att.items);
  return (
    <>
      <ul class="flex flex-wrap gap-1.5 px-3 pt-3">
        <For each={props.att.items()}>
          {(u) => {
            const bad = () => notSent(u);
            return (
              <li
                title={status(u) || u.file.name}
                class={cn(
                  "inline-flex max-w-56 items-center gap-1.5 rounded-md border bg-muted/50 py-0.5 pr-0.5 pl-2 text-xs",
                  bad() && "border-dashed text-muted-foreground",
                )}
              >
                <Switch fallback={<Paperclip class="size-3.5 shrink-0 text-muted-foreground" />}>
                  <Match when={u.state === "uploading"}>
                    <LoaderCircle class="size-3.5 shrink-0 animate-spin text-muted-foreground motion-reduce:animate-none" />
                  </Match>
                  <Match when={bad()}>
                    <CircleAlert class="size-3.5 shrink-0 text-amber-600 dark:text-amber-500" />
                  </Match>
                </Switch>
                <span class={cn("truncate", bad() && "line-through")}>{u.file.name}</span>
                <Show when={status(u)}>
                  <span class="sr-only">{`: ${status(u)}`}</span>
                </Show>
                <button
                  type="button"
                  aria-label={t("composer.attach.remove", u.file.name)}
                  title={t("composer.attach.remove", u.file.name)}
                  onClick={() => props.att.remove(u.uid)}
                  class="inline-flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
                >
                  <X class="size-3" />
                </button>
              </li>
            );
          }}
        </For>
      </ul>
      <p class="sr-only" aria-live="polite" aria-atomic="true">
        {said()}
      </p>
    </>
  );
}
