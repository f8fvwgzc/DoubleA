import { For, Show } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { Sparkles } from "lucide-solid";
import { useDecideProposal } from "~/api/mutations/runs";
import { oceKeys } from "~/api/queries/oce";
import { useAgentProposals } from "~/api/queries/runs";
import type { AgentProposal } from "~/api/types";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useLookup } from "~/lib/lookup";
import { useRunDrawer } from "~/lib/runs/drawer";
import { useSession } from "~/lib/session";
import { ago } from "~/lib/utils";

/**
 * Agents proposed by an agent that may design agents (R32, back with R90; see "Ask"). Accept runs the normal
 * create flow with the same Cedar checks as creating it by hand (agent managers, or owners of its teams), so
 * the new agent also lands in OpenClaw Enterprise; reject drops it. Hidden when none wait.
 */
export function AgentProposals() {
  const s = useSession();
  const proposals = useAgentProposals(s.wsId);
  return (
    <Show when={proposals.isSuccess && proposals.data.length}>
      <section aria-label={t("agents.proposals.label")} class="flex flex-col border-b">
        <h2 class="flex items-center gap-2 px-4 pt-4 pb-2 text-sm font-medium">
          <Sparkles class="size-4 text-violet-500" />
          {t("agents.proposals.heading")}
          <span class="text-muted-foreground tabular-nums">{proposals.data!.length}</span>
        </h2>
        <For each={proposals.data}>{(p) => <ProposalRow p={p} />}</For>
      </section>
    </Show>
  );
}

/** One proposal with its own mutation, so deciding another one never re-enables these buttons. */
function ProposalRow(props: { p: AgentProposal }) {
  const s = useSession();
  const l = useLookup();
  const drawer = useRunDrawer();
  const qc = useQueryClient();
  const decide = useDecideProposal();
  // The server's rule (R32): agent managers, or owners of every team the proposal names.
  const mayDecide = () =>
    !s.readOnly() &&
    (s.can("agent.manage") ||
      (props.p.team_ids.length > 0 && props.p.team_ids.every((id) => s.teamRole(id) === "owner")));
  // Stays locked after success too, until the list drops the row: a second accept is never sent.
  const busy = () => decide.isPending || decide.isSuccess;
  const decideIt = (accept: boolean) => {
    const ws = s.wsId()!;
    // The row leaves the list on success, so the follow-up rides on the promise; the mutation reports errors.
    void decide.mutateAsync({ id: props.p.id, accept }).then(
      () => qc.invalidateQueries({ queryKey: oceKeys.status(ws) }),
      () => undefined,
    );
  };
  return (
    <article class="flex flex-col gap-2 px-4 py-3 text-sm">
      <div class="flex flex-wrap items-center gap-2">
        <span class="font-medium">{props.p.name}</span>
        <span class="text-muted-foreground">{props.p.key}</span>
        <Badge variant="outline">{props.p.harness_key}</Badge>
        <For each={props.p.team_ids}>
          {(id) => <Badge variant="secondary">{l.team(id)?.key ?? t("agents.proposals.team")}</Badge>}
        </For>
        <time class="ml-auto text-xs text-muted-foreground tabular-nums" datetime={props.p.created_at}>
          {ago(props.p.created_at)}
        </time>
      </div>
      <Show when={props.p.description}>
        <p class="text-muted-foreground">{props.p.description}</p>
      </Show>
      <Show when={props.p.skills.length}>
        <p class="text-xs text-muted-foreground">{t("agents.proposals.skills", props.p.skills.join(", "))}</p>
      </Show>
      <details class="text-xs">
        <summary class="cursor-pointer text-muted-foreground select-none">
          {t("agents.proposals.profile")}
        </summary>
        <pre class="mt-2 max-h-64 overflow-auto rounded-md bg-muted/40 p-2 font-sans whitespace-pre-wrap">
          {props.p.body}
        </pre>
      </details>
      <div class="flex items-center gap-2">
        <Show when={mayDecide()}>
          <Button size="sm" disabled={busy()} onClick={() => decideIt(true)}>
            {t("agents.proposals.accept", props.p.name)}
          </Button>
          <Button size="sm" variant="outline" disabled={busy()} onClick={() => decideIt(false)}>
            {t("agents.proposals.reject")}
          </Button>
        </Show>
        <Show when={props.p.run_id}>
          {(run) => (
            <Button size="sm" variant="link" class="ml-auto h-8 px-0" onClick={() => drawer.openById(run())}>
              {t("agents.proposals.seeRun")}
            </Button>
          )}
        </Show>
      </div>
    </article>
  );
}
