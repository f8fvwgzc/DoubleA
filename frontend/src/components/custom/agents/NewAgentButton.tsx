import { createQuery } from "@tanstack/solid-query";
import { Show } from "solid-js";
import { Plus } from "lucide-solid";
import { ok } from "~/api/client";
import * as sdk from "~/api/gen/sdk.gen";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { chatKeys } from "~/lib/chat/keys";
import { useChatModels } from "~/lib/chat/models";
import { useSession } from "~/lib/session";

/** The key field of the OpenAI card on /organization (OpenAIKeyCard). */
const OPENAI_FIELD = "openai-key";
const HINT_ID = "new-agent-openai-hint";

/**
 * Whether OpenAI is set up: the enabled models have loaded with at least one. True while they load or when
 * the list fails (the server refuses a new agent anyway, with 400). The query shares useChatModels' key only
 * to read its status; useChatModels also refreshes the list when OpenAI settings are saved.
 */
function useOpenAIReady(ws: () => string | null | undefined) {
  const s = useSession();
  const models = useChatModels(ws);
  const q = createQuery(() => ({
    queryKey: chatKeys.models(ws() ?? ""),
    queryFn: () => ok(sdk.listChatModels()),
    enabled: !!ws() && s.agentic() && s.can("agent.use"),
  }));
  return () => !q.isSuccess || models.models().length > 0;
}

/**
 * "+ New agent" (R46). Every new agent is also made in OpenClaw Enterprise with a model (R90), so it is
 * disabled while OpenAI is not set up, with a hint that leads admins to the OpenAI card.
 */
export function NewAgentButton(props: { onClick: () => void }) {
  const s = useSession();
  const ready = useOpenAIReady(s.wsId);
  // The OpenAI card is shown to workspace admins only: others get the hint as text.
  const admin = () => s.can("settings.manage");
  const jump = (e: MouseEvent) => {
    e.preventDefault();
    const field = document.getElementById(OPENAI_FIELD);
    field?.scrollIntoView({ block: "center" });
    field?.focus({ preventScroll: true });
  };
  return (
    <div class="flex shrink-0 items-center gap-3">
      <Show when={!ready()}>
        <Show
          when={admin()}
          fallback={
            <span id={HINT_ID} class="text-xs text-muted-foreground">
              {t("agents.page.setupOpenAI")}
            </span>
          }
        >
          <a
            id={HINT_ID}
            href={`#${OPENAI_FIELD}`}
            onClick={jump}
            class="text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
          >
            {t("agents.page.setupOpenAI")}
          </a>
        </Show>
      </Show>
      <Button
        size="sm"
        variant="outline"
        disabled={!ready()}
        aria-describedby={ready() ? undefined : HINT_ID}
        onClick={() => props.onClick()}
      >
        <Plus />
        {t("agents.page.newAgent")}
      </Button>
    </div>
  );
}
