import { createSignal, For, Show } from "solid-js";
import { Bot } from "lucide-solid";
import { useAgenticStatus } from "~/api/queries/oce";
import { useAgents } from "~/api/queries/runs";
import { AgentEditor, type EditTarget } from "~/components/custom/agents/AgentEditor";
import { AgentProposals } from "~/components/custom/agents/AgentProposals";
import { AgentRow } from "~/components/custom/agents/AgentRow";
import { AskAgent } from "~/components/custom/agents/AskAgent";
import { NewAgentButton } from "~/components/custom/agents/NewAgentButton";
import { OceHeader } from "~/components/custom/agents/OceHeader";
import { Agentic } from "~/components/custom/common/Agentic";
import { Button } from "~/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "~/components/ui/card";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { useCanCreateAgents } from "~/lib/agents/usable";
import { useSession } from "~/lib/session";
import { AgentsRecentRuns } from "./AgentsRecentRuns";

/**
 * Agent setup on /organization (R82): what /agents had before it became the chat page (/agent, R85). No agent
 * is built in (R89): people who may create agents add each one with "New agent" and edit them (R46). Each
 * agent is also an Agent in OpenClaw Enterprise (R90): the header shows the connection, each row its state.
 * Ask the agent that may design agents, decide its proposals (R32) and open recent runs.
 * Agentic only, and only for people who may use agents (guests may not, Cedar): nothing is fetched otherwise.
 */
export function AgentsSection() {
  const s = useSession();
  return (
    <Agentic>
      <Show when={s.can("agent.use")}>
        <AgentsBody />
      </Show>
    </Agentic>
  );
}

type Status = ReturnType<typeof useAgenticStatus>;

function AgentsBody() {
  const s = useSession();
  const agents = useAgents(s.wsId);
  // One status query for the header and every row (it polls while an agent starts).
  const status = useAgenticStatus(s.wsId);
  const [target, setTarget] = createSignal<EditTarget>();
  // Agent managers may create agents for any team; team owners for teams they own (the server decides).
  const mayCreate = useCanCreateAgents();
  return (
    <>
      <section aria-labelledby="org-agents-title">
        <Card class="gap-0 overflow-hidden py-0">
          <CardHeader class="flex items-start justify-between gap-4 border-b px-4 py-4">
            <div class="grid min-w-0 gap-1.5">
              <CardTitle class="flex items-center gap-2">
                <Bot class="size-4 shrink-0 text-violet-500" />
                <h2 id="org-agents-title">{t("agents.page.list")}</h2>
              </CardTitle>
              <CardDescription>{t("agents.org.desc")}</CardDescription>
              <OceHeader status={status} />
            </div>
            <Show when={mayCreate()}>
              <NewAgentButton onClick={() => setTarget({})} />
            </Show>
          </CardHeader>
          <AskAgent />
          <AgentProposals />
          <AgentList
            agents={agents}
            status={status}
            mayCreate={mayCreate()}
            onEdit={(key) => setTarget({ key })}
          />
        </Card>
      </section>
      <AgentsRecentRuns />
      <Show when={target()} keyed>
        {(x) => <AgentEditor target={x} onClose={() => setTarget(undefined)} />}
      </Show>
    </>
  );
}

/** The agents, one row each; `data` is read only after success (a pending read would suspend the page). */
function AgentList(props: {
  agents: ReturnType<typeof useAgents>;
  status: Status;
  mayCreate: boolean;
  onEdit: (key: string) => void;
}) {
  // An agent's OCE state, matched by key; none until the status has loaded. No Console link while OCE is
  // not connected (the server still sends one).
  const oceOf = (key: string | null | undefined) => {
    if (!props.status.isSuccess) return undefined;
    const d = props.status.data;
    const a = d.agents.find((x) => x.key === key);
    return a && !d.oce.connected ? { ...a, console_url: null } : a;
  };
  return (
    <Show
      when={props.agents.isSuccess}
      fallback={
        <Show
          when={props.agents.isError}
          fallback={
            <div class="flex flex-col gap-2 px-4 py-3" aria-busy="true">
              <Skeleton class="h-5 w-1/2" />
              <Skeleton class="h-5 w-1/3" />
            </div>
          }
        >
          <div class="flex items-center gap-3 px-4 py-4 text-sm text-muted-foreground">
            <p role="alert">{t("agents.org.loadFailed")}</p>
            <Button size="sm" variant="ghost" class="h-7" onClick={() => void props.agents.refetch()}>
              {t("common.retry")}
            </Button>
          </div>
        </Show>
      }
    >
      <Show
        when={props.agents.data!.length > 0}
        fallback={
          <div class="flex flex-col gap-1 px-4 py-5 text-sm">
            <p class="font-medium">{t("agents.page.empty")}</p>
            <p class="text-muted-foreground">
              {props.mayCreate ? t("agents.page.emptyHint") : t("agents.none.ask")}
            </p>
          </div>
        }
      >
        {/* The rows draw their own bottom border: the card's edge replaces the last one. */}
        <div class="[&>*:last-child]:border-b-0">
          <For each={props.agents.data}>
            {(a) => <AgentRow agent={a} oce={oceOf(a.user.agent_key)} onEdit={props.onEdit} />}
          </For>
        </div>
      </Show>
    </Show>
  );
}
