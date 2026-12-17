import { Show } from "solid-js";
import { Badge } from "~/components/ui/badge";
import { t } from "~/i18n";
import { fmtDate } from "~/i18n/format";

type State = { set: boolean; hint?: string | null; updated_at?: string | null };

/** "Set · sk-…a1b2 · Dec 16" or "Not set". Values are never shown; the server sends hints only. */
export function SecretStatus(props: { state?: State }) {
  return (
    <Show when={props.state?.set} fallback={<Badge variant="outline">{t("org.notSet")}</Badge>}>
      <span class="flex items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="secondary">{t("org.set")}</Badge>
        <code>{props.state?.hint}</code>
        <Show when={props.state?.updated_at}>{(at) => <span>· {fmtDate(at())}</span>}</Show>
      </span>
    </Show>
  );
}
