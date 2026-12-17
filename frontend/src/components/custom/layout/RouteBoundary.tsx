import {
  createEffect,
  createSignal,
  ErrorBoundary,
  on,
  onCleanup,
  onMount,
  Show,
  Suspense,
  untrack,
  type Accessor,
  type JSX,
  type ParentProps,
} from "solid-js";
import { useIsRouting, useLocation } from "@solidjs/router";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { canReloadNow, deployState, isChunkError, reloadOnce, updateReady } from "~/lib/deploy";
import { cn } from "~/lib/utils";

/** navigator.onLine as a signal. */
export function useOnline(): Accessor<boolean> {
  const [online, setOnline] = createSignal(navigator.onLine);
  const sync = () => setOnline(navigator.onLine);
  addEventListener("online", sync);
  addEventListener("offline", sync);
  onCleanup(() => {
    removeEventListener("online", sync);
    removeEventListener("offline", sync);
  });
  return online;
}

/** What a page looks like while its chunk loads: a title bar and a few list rows. */
export function PageSkeleton() {
  return (
    <output class="block space-y-3 p-6" aria-busy="true">
      <span class="sr-only">{t("routes.loading")}</span>
      <Skeleton class="h-6 w-48" />
      <Skeleton class="h-4 w-full" />
      <Skeleton class="h-4 w-5/6" />
      <Skeleton class="h-4 w-11/12" />
      <Skeleton class="h-4 w-2/3" />
    </output>
  );
}

function RouteError(props: { error: unknown; reset: () => void; class?: string }) {
  const loc = useLocation();
  const online = useOnline();
  // The fallback only lives while errored: going to another page clears the error.
  createEffect(
    on(
      () => loc.pathname,
      () => props.reset(),
      { defer: true },
    ),
  );
  onMount(() => console.error(props.error));
  const chunk = () => isChunkError(props.error);
  const fresh = () => chunk() && updateReady(); // a newer build is live: only a reload helps
  // The page can't render without the new build: reload once it is safe (online, no save in flight).
  createEffect(() => fresh() && canReloadNow() && reloadOnce());
  // Offline chunk error: the screen promises a retry, so retry the import when the browser is back online.
  createEffect(on(online, (o) => o && chunk() && !fresh() && props.reset(), { defer: true }));
  const text = () => {
    if (fresh()) return t("routes.newVersion");
    if (chunk() && !online()) return t("routes.offline");
    return t("routes.loadFailed");
  };
  return (
    // While deploy.ts asks the server / reloads, show a skeleton instead of a flash of error.
    <Show when={deployState() === "idle"} fallback={<PageSkeleton />}>
      <div
        role="alert"
        class={cn("flex flex-col items-center justify-center gap-3 px-6 py-24 text-center", props.class)}
      >
        <p class="font-medium">{text()}</p>
        <Show when={import.meta.env.DEV && !chunk()}>
          <pre class="max-w-xl text-xs whitespace-pre-wrap text-muted-foreground">{String(props.error)}</pre>
        </Show>
        <div class="flex gap-2">
          <Show when={!fresh()}>
            <Button size="sm" variant="outline" onClick={() => props.reset()}>
              {t("routes.tryAgain")}
            </Button>
          </Show>
          <Show when={chunk()}>
            <Button size="sm" variant={fresh() ? "default" : "ghost"} onClick={() => location.reload()}>
              {t("routes.reload")}
            </Button>
          </Show>
        </div>
      </div>
    </Show>
  );
}

/**
 * Error + loading boundary for a route (R66). In the app shell it wraps the page, so the sidebar and
 * header stay when a page fails or loads. Errors reset on navigation; a missing chunk after a deploy
 * says "new version" and offers Reload.
 */
export function RouteBoundary(props: ParentProps<{ fallback?: JSX.Element; class?: string }>) {
  return (
    <ErrorBoundary
      fallback={(error, reset) => <RouteError error={error} reset={reset} class={props.class} />}
    >
      <Suspense fallback={props.fallback ?? <PageSkeleton />}>{props.children}</Suspense>
    </ErrorBoundary>
  );
}

const BAR = {
  idle: "scale-x-0 opacity-0",
  run: "scale-x-75 opacity-100 transition-transform duration-[3s] ease-out",
  done: "scale-x-100 opacity-0 transition-[opacity,scale] duration-200",
};

/**
 * Thin top bar while a navigation waits (lazy chunk, route preload). Appears only after 150 ms, so
 * instant (preloaded) navigations never flash it; finishes by filling up and fading out.
 */
export function RouteProgress() {
  const routing = useIsRouting();
  const [phase, setPhase] = createSignal<keyof typeof BAR>("idle");
  createEffect(() => {
    let id: ReturnType<typeof setTimeout> | undefined;
    if (routing()) id = setTimeout(() => setPhase("run"), 150);
    else if (untrack(phase) === "run") {
      setPhase("done");
      id = setTimeout(() => setPhase("idle"), 250);
    }
    onCleanup(() => clearTimeout(id));
  });
  return (
    <div
      aria-hidden="true"
      class={cn(
        "pointer-events-none fixed inset-x-0 top-0 z-50 h-0.5 origin-left bg-primary motion-reduce:transition-none",
        BAR[phase()],
      )}
    />
  );
}
