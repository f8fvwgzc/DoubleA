import { createSignal, onMount, Show } from "solid-js";
import { useNavigate, useSearchParams } from "@solidjs/router";
import { LoaderCircle } from "lucide-solid";
import { applyToken, redeemEntra } from "~/api/mutations/session";
import type { LoginOut } from "~/api/types";
import { AuthFrame } from "~/components/custom/session/AuthFrame";
import { entraNotice, redeemNotice, setNotice, type Notice } from "~/components/custom/session/notice";
import { RolePicker } from "~/components/custom/session/RolePicker";
import { Card, CardContent } from "~/components/ui/card";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { authStatus } from "~/stores/auth";
import { toast } from "~/stores/toast";

/** Tickets already sent: one works only once, so a second run (remount, re-render) must never post it. */
const sent = new Set<string>();
const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/**
 * Where work-svc returns after Microsoft (R60): `?t=<ticket>` or `?error=cancel|failed|denied`. The ticket
 * leaves the address bar (and history) at once and is redeemed once; then the same steps as a password
 * login: the role picker for several roles, else the app. A failure goes to the sign-in card with a note.
 */
export default function AuthCallbackPage() {
  usePageMeta(() => ({ title: t("auth.callback.title"), crumbs: [] }));
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const ticket = first(params.t);
  const error = first(params.error);
  const [pick, setPick] = createSignal<LoginOut | null>(null);
  const home = () => navigate("/", { replace: true });
  const fail = (n: Notice) => {
    // Already signed in (another tab, or a session restored at boot): the card isn't shown, so a toast.
    if (authStatus() === "authed") toast(n.text(), n.kind);
    else setNotice(n);
    home();
  };

  onMount(() => {
    if (!ticket) return error ? fail(entraNotice(error)) : home();
    navigate("/auth/callback", { replace: true });
    if (sent.has(ticket)) return;
    sent.add(ticket);
    redeemEntra(ticket)
      .then(async (out) => {
        if (out.needs_role_selection) return setPick(out);
        if (out.token) await applyToken(out.token);
        home();
      })
      .catch((e: unknown) => fail(redeemNotice(e)));
  });

  return (
    <AuthFrame>
      <Card class="w-full max-w-sm shadow-lg shadow-black/5 dark:shadow-black/30">
        <CardContent>
          <Show
            when={pick()}
            fallback={
              <output class="flex items-center gap-3 text-sm text-muted-foreground">
                <LoaderCircle class="size-4 animate-spin motion-reduce:animate-none" />
                {t("auth.callback.working")}
              </output>
            }
          >
            {(r) => (
              <RolePicker
                roles={r().roles}
                selectionToken={r().selection_token!}
                onBack={home}
                onDone={home}
              />
            )}
          </Show>
        </CardContent>
      </Card>
    </AuthFrame>
  );
}
