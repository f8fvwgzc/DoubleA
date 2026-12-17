import { createSignal, For, onMount } from "solid-js";
import { ArrowLeft, Building, ShieldCheck } from "lucide-solid";
import { ApiError } from "~/api/client";
import { reason } from "~/api/mutations/feedback";
import { selectRole } from "~/api/mutations/session";
import type { RoleOption } from "~/api/types";
import { t } from "~/i18n";
import { toast } from "~/stores/toast";
import { cn } from "~/lib/utils";
import { roleLabel } from "../common/role";

type Props = { roles: RoleOption[]; selectionToken: string; onBack: () => void; onDone?: () => void };

/**
 * R12: a user with several login roles (e.g. platform_admin + workspace_admin) picks one. It replaces the
 * form that had focus, so its heading takes focus. An expired selection goes back to sign in again.
 */
export function RolePicker(props: Props) {
  const [busy, setBusy] = createSignal<string | null>(null);
  let heading: HTMLHeadingElement | undefined;
  onMount(() => heading?.focus());
  const pick = async (o: RoleOption) => {
    setBusy(o.label);
    try {
      await selectRole(props.selectionToken, o);
      props.onDone?.();
    } catch (e) {
      const expired = e instanceof ApiError && e.status === 401;
      toast.error(expired ? t("auth.errors.selectionExpired") : reason(e));
      setBusy(null);
      if (expired) props.onBack();
      else heading?.focus(); // the disabled role button lost focus
    }
  };
  return (
    <div class="flex flex-col gap-4">
      <div class="flex flex-col gap-1.5">
        <h2
          ref={(el) => (heading = el)}
          tabindex="-1"
          class="text-lg font-semibold tracking-tight outline-none"
        >
          {t("auth.chooseRole")}
        </h2>
        <p class="text-sm text-muted-foreground">{t("auth.chooseRoleHint")}</p>
      </div>
      <ul aria-label={t("auth.roles")} class="flex flex-col gap-2">
        <For each={props.roles}>
          {(o) => (
            <li>
              <button
                aria-busy={busy() === o.label}
                disabled={!!busy()}
                onClick={() => pick(o)}
                class={cn(
                  "flex w-full items-center gap-3 rounded-lg border p-3 text-left transition-colors outline-none hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-60",
                  busy() === o.label && "ring-2 ring-primary disabled:opacity-100",
                )}
              >
                {o.role === "platform_admin" ? (
                  <ShieldCheck class="size-5 shrink-0 text-amber-500" />
                ) : (
                  <Building class="size-5 shrink-0 text-indigo-500" />
                )}
                <span class="flex min-w-0 flex-col">
                  <span class="text-sm font-medium">{roleLabel(o.role)}</span>
                  <span class="truncate text-xs text-muted-foreground">
                    {o.role === "platform_admin" ? t("auth.platformConsole") : o.workspace_name}
                  </span>
                </span>
              </button>
            </li>
          )}
        </For>
      </ul>
      <button
        class="inline-flex items-center gap-1.5 self-start rounded-sm text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50"
        onClick={() => props.onBack()}
      >
        <ArrowLeft class="size-3.5" />
        {t("auth.anotherAccount")}
      </button>
    </div>
  );
}
