import {
  createEffect,
  createSignal,
  lazy,
  Match,
  on,
  onCleanup,
  Show,
  Switch,
  type ParentProps,
} from "solid-js";
import { useBeforeLeave, useCurrentMatches, useLocation } from "@solidjs/router";
import { logout } from "~/api/mutations/session";
import { useMe } from "~/api/queries/session";
import { AppShell } from "~/components/custom/layout/AppShell";
import { RouteBoundary, RouteProgress, useOnline } from "~/components/custom/layout/RouteBoundary";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { canReloadNow } from "~/lib/deploy";
import { PageMetaProvider, usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { authStatus } from "~/stores/auth";

const LoginPage = lazy(() => import("~/pages/LoginPage"));
const ConsolePage = lazy(() => import("~/pages/ConsolePage"));
const authed = () => authStatus() === "authed";

/**
 * While the session is restored or /me loads. After 4 s it says why it waits (connecting / offline);
 * when /me failed it offers Try again and Sign out instead of waiting forever.
 */
function Splash(props: { failed?: boolean; retry?: () => void }) {
  const online = useOnline();
  const [slow, setSlow] = createSignal(false);
  const id = setTimeout(() => setSlow(true), 4000);
  onCleanup(() => clearTimeout(id));
  return (
    <div class="flex h-dvh flex-col items-center justify-center gap-4 p-6 text-center">
      <span class="text-lg font-semibold tracking-tight">DoubleA</span>
      <Show
        when={props.failed && online()}
        fallback={
          <output aria-busy="true" class="flex flex-col items-center gap-3">
            <Skeleton class="h-1.5 w-40" />
            <p
              class="min-h-5 text-sm text-muted-foreground transition-opacity"
              classList={{ "opacity-0": !slow() }}
            >
              {online() ? t("routes.connecting") : t("routes.offline")}
            </p>
          </output>
        }
      >
        <p role="alert" class="text-sm text-muted-foreground">
          {t("routes.sessionFailed")}
        </p>
        <div class="flex gap-2">
          <Button size="sm" onClick={() => props.retry?.()}>
            {t("routes.tryAgain")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void logout()}>
            {t("routes.signOut")}
          </Button>
        </div>
      </Show>
    </div>
  );
}

/** Tab title for a screen outside the app shell; the screen's own usePageMeta() stacks on top. */
function Titled(props: ParentProps<{ title: string }>) {
  usePageMeta(() => ({ title: props.title, crumbs: [] }));
  return <>{props.children}</>;
}

/** A newer build is live (deploy.ts): take it on the next navigation, as a full page load. */
function useReloadOnNavigate() {
  const loc = useLocation();
  useBeforeLeave((e) => {
    if (e.defaultPrevented || typeof e.to !== "string" || !canReloadNow()) return;
    // Only when the page changes: a search box rewriting ?q= must not reload under the user's typing.
    if (new URL(e.to, location.href).pathname === loc.pathname) return;
    e.preventDefault();
    if (e.options?.replace) location.replace(e.to);
    else location.assign(e.to);
  });
  // Back/forward (a history delta, not a path): reload once the new location is shown.
  createEffect(
    on(
      () => loc.pathname,
      () => canReloadNow() && location.reload(),
      { defer: true },
    ),
  );
}

/**
 * Who sees what (R60, R64): a public route (`info.public`, e.g. the Microsoft callback) → itself, outside
 * the session gate; restoring the session → splash; signed out → login; platform_admin → console; a
 * workspace role → the app. Every screen has a tab title and an error/loading boundary.
 */
export function Root(props: ParentProps) {
  const s = useSession();
  const me = useMe(); // same query as the session's; here only for its error state
  const matches = useCurrentMatches();
  const open = () => !!(matches().at(-1)?.route.info as { public?: boolean } | undefined)?.public;
  useReloadOnNavigate();
  return (
    <PageMetaProvider>
      <RouteProgress />
      <RouteBoundary fallback={<Splash />} class="h-dvh">
        <Switch fallback={<Splash failed={me.isError && !me.isFetching} retry={() => void me.refetch()} />}>
          <Match when={open()}>{props.children}</Match>
          <Match when={authStatus() === "anon"}>
            <Titled title={t("routes.signIn")}>
              <LoginPage />
            </Titled>
          </Match>
          <Match when={authed() && s.me() && s.isConsole()}>
            <Titled title={t("routes.console")}>
              <ConsolePage />
            </Titled>
          </Match>
          <Match when={authed() && s.me()}>
            <AppShell>{props.children}</AppShell>
          </Match>
        </Switch>
      </RouteBoundary>
    </PageMetaProvider>
  );
}
