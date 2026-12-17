import { A } from "@solidjs/router";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { AGENT_PATH } from "~/lib/chat/paths";

/** Small states of the Agent page (R82): loading a chat, a chat that is not there, a read that failed. */

const PANE = "flex min-h-0 flex-1 flex-col items-center justify-center gap-2 p-6 text-center";

export function ChatLoading() {
  return (
    <div class={`${PANE} text-sm text-muted-foreground`} aria-busy="true">
      {t("chat.loading")}
    </div>
  );
}

/** A number this person has no chat under (deleted, or another person's link). */
export function ChatMissing(props: { onNew: () => void }) {
  return (
    <div class={PANE}>
      <p class="max-w-sm text-sm text-muted-foreground">{t("chat.notFound")}</p>
      <A
        href={AGENT_PATH}
        onClick={() => props.onNew()}
        class="rounded-sm text-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        {t("chat.notFoundLink")}
      </A>
    </div>
  );
}

/** A read failed (server down, network): say so, with a way to try again. `class` places it. */
export function ChatFailed(props: { text: string; onRetry: () => void; class?: string }) {
  return (
    <div role="alert" class={props.class ?? PANE}>
      <p class="max-w-sm text-sm text-muted-foreground">{props.text}</p>
      <Button variant="outline" size="sm" onClick={() => props.onRetry()}>
        {t("common.retry")}
      </Button>
    </div>
  );
}
