import { createEffect, createMemo, createSignal, onCleanup, Show, type Accessor } from "solid-js";
import { Dynamic } from "solid-js/web";
import { CircleAlert, CircleCheck, Info, LoaderCircle, X } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { dismiss, toasts, type Toast, type ToastKind } from "~/stores/toast";

const ICON = { ok: CircleCheck, error: CircleAlert, info: Info, loading: LoaderCircle };
const TONE: Record<ToastKind, string> = {
  ok: "text-emerald-600 dark:text-emerald-400",
  error: "text-destructive",
  info: "text-sky-600 dark:text-sky-400",
  loading: "text-muted-foreground animate-spin motion-reduce:animate-none",
};
const EXIT_MS = 150; // exit faster than enter (200 ms)
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * Runs `close` after the toast's duration, counting only while not paused (hover, focus, hidden tab).
 * A replaced toast (same id, new content: toast.promise) starts a fresh countdown.
 */
function autoClose(item: Accessor<Toast | undefined>, paused: Accessor<boolean>, close: () => void) {
  let last: Toast | undefined;
  let left = 0;
  createEffect(() => {
    const x = item();
    if (x !== last) {
      last = x;
      left = x?.duration ?? 0;
    }
    if (!x || left <= 0 || paused()) return;
    const since = Date.now();
    const timer = setTimeout(close, left);
    // Resuming always leaves at least a second to read it.
    onCleanup(() => {
      clearTimeout(timer);
      left = Math.max(1000, left - (Date.now() - since));
    });
  });
}

/** Keyboard focus on a toast about to go moves to a neighbour's close button instead of <body>. */
function handOffFocus(li: HTMLLIElement | undefined) {
  const a = document.activeElement;
  if (!li || !a || !li.contains(a) || !a.matches(":focus-visible")) return;
  const next = li.nextElementSibling ?? li.previousElementSibling;
  next?.querySelector<HTMLElement>("[data-toast-close]")?.focus();
}

/** One toast: kind icon, text, optional description and action, close button. */
export function ToastItem(props: { id: number; paused: boolean }) {
  const item = createMemo(() => toasts().find((x) => x.id === props.id));
  const [leaving, setLeaving] = createSignal(false);
  let li: HTMLLIElement | undefined;
  const close = () => {
    if (leaving()) return;
    setLeaving(true);
    setTimeout(
      () => {
        handOffFocus(li);
        dismiss(props.id);
      },
      reducedMotion() ? 0 : EXIT_MS,
    );
  };
  autoClose(item, () => props.paused || leaving(), close);

  // A plain list item: ToastAnnouncer speaks it (a role here would break the list and double-announce).
  return (
    <Show when={item()}>
      {(x) => (
        <li
          ref={(node) => (li = node)}
          class={cn(
            "pointer-events-auto relative flex w-full items-start gap-3 rounded-lg border bg-popover py-3 pr-9 pl-3.5 text-popover-foreground shadow-lg shadow-black/5 outline-none motion-reduce:animate-none dark:shadow-black/30",
            leaving()
              ? "animate-out duration-150 fade-out-0 fill-mode-forwards slide-out-to-right-full"
              : "animate-in duration-200 fade-in-0 slide-in-from-bottom-4",
          )}
        >
          <Dynamic component={ICON[x().kind]} class={cn("mt-0.5 size-4 shrink-0", TONE[x().kind])} />
          <div class="flex min-w-0 flex-1 flex-col gap-0.5">
            <p class="text-sm font-medium break-words">{x().text}</p>
            <Show when={x().description}>
              <p class="text-sm break-words text-muted-foreground">{x().description}</p>
            </Show>
          </div>
          <Show when={x().action}>
            {(a) => (
              <Button
                size="sm"
                variant="outline"
                class="-my-0.5 h-7 shrink-0 px-2.5 text-xs"
                onClick={() => {
                  a().run();
                  close();
                }}
              >
                {a().label}
              </Button>
            )}
          </Show>
          <button
            type="button"
            data-toast-close=""
            aria-label={t("common.dismiss")}
            title={t("common.dismiss")}
            class="absolute top-2 right-2 rounded-md p-1 text-muted-foreground/70 outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
            onClick={close}
          >
            <X class="size-3.5" />
          </button>
        </li>
      )}
    </Show>
  );
}
