import { createSignal, Match, Show, Switch } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { Send } from "lucide-solid";
import { ApiError } from "~/api/client";
import { useStartRun } from "~/api/mutations/runs";
import { oceKeys, useDesigner } from "~/api/queries/oce";
import { Button } from "~/components/ui/button";
import { Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { useUsableAgents } from "~/lib/agents/usable";
import { useRunDrawer } from "~/lib/runs/drawer";
import { useSession } from "~/lib/session";

/**
 * "Ask" on /organization (R32, R90): describe an agent you need and the agent an admin marked "May design new
 * agents" works on it in a chat run (`POST /runs`, watched in the live view); what it proposes shows under
 * "Proposed agents". Hidden when the workspace has no agents (the list below shows the empty state). With no
 * such agent yet, the server's 409 text shows in place of the form.
 */
export function AskAgent() {
  const s = useSession();
  const agents = useUsableAgents(s.wsId);
  // Only once the agents have loaded and there is one: with none the server would answer 409 on every visit.
  return (
    <Show when={agents.list().length > 0}>
      <DesignerAsk ws={s.wsId} />
    </Show>
  );
}

function DesignerAsk(props: { ws: () => string | null | undefined }) {
  const designer = useDesigner(props.ws);
  // 409: no agent may design agents yet. Any other failure gets a retry.
  const noDesigner = () => designer.error instanceof ApiError && designer.error.status === 409;
  return (
    <Switch>
      {/* `data` only after success: a pending read would suspend the page. */}
      <Match when={designer.isSuccess && designer.data.agent_key}>
        {(key) => <AskForm agentKey={key()} />}
      </Match>
      <Match when={designer.isError && noDesigner()}>
        <output class="block border-b px-4 py-3 text-sm text-muted-foreground">
          {designer.error?.message}
        </output>
      </Match>
      <Match when={designer.isError}>
        <div class="flex items-center gap-3 border-b px-4 py-3 text-sm text-muted-foreground">
          <output>{t("agents.ask.failed")}</output>
          <Button size="sm" variant="ghost" class="h-7" onClick={() => void designer.refetch()}>
            {t("common.retry")}
          </Button>
        </div>
      </Match>
    </Switch>
  );
}

/** The request to the designer: one text and Ask. */
function AskForm(props: { agentKey: string }) {
  const s = useSession();
  const qc = useQueryClient();
  const drawer = useRunDrawer();
  const start = useStartRun();
  const [text, setText] = createSignal("");
  const send = (e: Event) => {
    e.preventDefault();
    const message = text().trim();
    if (!message || start.isPending) return;
    start.mutate(
      { agent_key: props.agentKey, kind: "chat", message },
      {
        onSuccess: (r) => {
          setText("");
          drawer.open({ id: r.run_id, number: r.number });
          // The run may start the designer in OCE.
          void qc.invalidateQueries({ queryKey: oceKeys.status(s.wsId()!) });
        },
      },
    );
  };
  return (
    <form onSubmit={send} class="flex items-end gap-2 border-b p-4" aria-label={t("agents.ask.label")}>
      <Textarea
        rows={2}
        aria-label={t("agents.ask.message")}
        placeholder={t("agents.ask.placeholder")}
        class="resize-none"
        value={text()}
        onInput={(e) => setText(e.currentTarget.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.isComposing) send(e);
        }}
      />
      <Button type="submit" class="shrink-0" disabled={start.isPending || !text().trim()}>
        <Send />
        {t("agents.ask.ask")}
      </Button>
    </form>
  );
}
