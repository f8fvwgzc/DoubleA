import { createSignal, onCleanup, onMount, Show } from "solid-js";
import { LoaderCircle } from "lucide-solid";
import { useProviders } from "~/api/queries/session";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { setNotice } from "./notice";

/** work-svc starts the Microsoft round trip; it comes back at /auth/callback (pages/AuthCallbackPage). */
const START = "/api/v1/auth/entra/start";

const MicrosoftLogo = () => (
  <svg viewBox="0 0 21 21" aria-hidden="true">
    <rect x="1" y="1" width="9" height="9" fill="#f25022" />
    <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
    <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
    <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
  </svg>
);

/**
 * White, full width, same height as the Sign In button (R60). With Microsoft Entra ID on in work-svc
 * (GET /auth/providers lists `entra`), a click leaves for Microsoft as a full page load; otherwise it
 * says sign-in is not set up. The provider list never holds up the form: a click waits for it if needed.
 */
export function MicrosoftButton() {
  const providers = useProviders();
  const [busy, setBusy] = createSignal(false);
  const [note, setNote] = createSignal<"soon" | "offline" | null>(null);
  // Back from Microsoft with the browser's Back button restores this page from the bfcache, still busy.
  const reset = (e: PageTransitionEvent) => e.persisted && setBusy(false);
  onMount(() => window.addEventListener("pageshow", reset));
  onCleanup(() => window.removeEventListener("pageshow", reset));

  const start = async () => {
    if (busy()) return;
    setNotice(null);
    setNote(null);
    setBusy(true);
    const list = providers.data ?? (await providers.refetch()).data;
    if (list?.includes("entra")) return location.assign(START);
    setBusy(false);
    setNote(list ? "soon" : "offline");
  };

  return (
    <div class="flex flex-col gap-2">
      <Button
        variant="outline"
        class="w-full bg-white text-neutral-900 hover:bg-neutral-50 dark:bg-white dark:text-neutral-900 dark:hover:bg-neutral-100"
        // aria-disabled, not disabled: a disabled button drops keyboard focus to the page when "not set up" shows
        aria-disabled={busy()}
        aria-busy={busy()}
        onClick={() => void start()}
      >
        <Show when={busy()} fallback={<MicrosoftLogo />}>
          <LoaderCircle class="animate-spin motion-reduce:animate-none" />
        </Show>
        {busy() ? t("auth.microsoftBusy") : t("auth.microsoft")}
      </Button>
      {/* Always mounted, only the text changes: a live region added with its text is often not read. */}
      <output class="text-sm text-muted-foreground empty:sr-only">
        {note() === "soon" ? t("auth.microsoftSoon") : note() === "offline" ? t("auth.errors.network") : ""}
      </output>
    </div>
  );
}
