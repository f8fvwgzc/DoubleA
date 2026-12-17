import { createMutation, useQueryClient, type QueryClient, type QueryKey } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import { oceKeys } from "../queries/oce";
import type { Agent, AgentIn, AgentProposal, ApprovalIn, ControlIn, RunIn, RunStarted } from "../types";
import { failed, oceSentence, settle } from "./feedback";

const startFailed = (e: unknown) => failed(t("sync.failed.runStart"), e);
const actionFailed = (e: unknown) => failed(t("sync.failed.runAction"), e);

/** Start a run (`POST /runs`, 202). Open the live view with the returned `run_id`. */
export function useStartRun() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (body: RunIn) => ok(sdk.createRun({ body })) as Promise<RunStarted>,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.runs(s.wsId()!) }),
    onError: startFailed,
  }));
}

/** "Run task": a code run in the sandbox. Answers 202 `{run_id, stream}` at once. */
export function useExecuteTask() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (v: { taskId: string; repositoryId?: string; agentKey?: string }) =>
      ok(
        sdk.executeTask({
          path: { task_id: v.taskId },
          query: { repository_id: v.repositoryId, agent_key: v.agentKey },
        }),
      ) as Promise<RunStarted>,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.runs(s.wsId()!) }),
    onError: startFailed,
  }));
}

/** Stop, pause, resume, message and approvals of one live run (its starter, or `agent.manage`). */
export function useRunActions(runId: () => string) {
  const path = () => ({ path: { run_id: runId() } });
  return {
    control: createMutation(() => ({
      mutationFn: (action: ControlIn["action"]) => ok(sdk.controlRun({ ...path(), body: { action } })),
      onError: actionFailed,
    })),
    message: createMutation(() => ({
      mutationFn: (text: string) => ok(sdk.messageRun({ ...path(), body: { text } })),
      onError: actionFailed,
    })),
    approve: createMutation(() => ({
      mutationFn: (v: { approvalId: string; decision: ApprovalIn["decision"] }) =>
        ok(
          sdk.approveRun({
            path: { run_id: runId(), approval_id: v.approvalId },
            body: { decision: v.decision },
          }),
        ),
      onError: actionFailed,
    })),
  };
}

/** Disable an agent: it can no longer act and oce-svc refuses new runs. History stays. Optimistic. */
export function useDisableAgent() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: AGENTS,
    mutationFn: (agentKey: string) => ok(sdk.deleteAgent({ path: { key: agentKey } })),
    onMutate: async (agentKey) => {
      const key = keys.agents(s.wsId()!);
      await qc.cancelQueries({ queryKey: key });
      const was = qc.getQueryData<Agent[]>(key)?.find((a) => a.user.agent_key === agentKey)?.user.is_active;
      setActive(qc, key, agentKey, false);
      return { key, was };
    },
    onError: (e, agentKey, ctx) => {
      if (ctx?.was !== undefined) setActive(qc, ctx.key, agentKey, ctx.was);
      failed(t("sync.failed.agentDisable"), e);
    },
    onSuccess: () => toast.success(t("sync.done.agentDisabled")),
    onSettled: (_d, _e, _k, ctx) => ctx && settle(qc, AGENTS, ctx.key),
  }));
}

const AGENTS = ["agents"] as const;
const setActive = (qc: QueryClient, key: QueryKey, agentKey: string, on: boolean) =>
  qc.setQueryData<Agent[]>(key, (l) =>
    l?.map((a) => (a.user.agent_key === agentKey ? { ...a, user: { ...a.user, is_active: on } } : a)),
  );

/** Accept (normal create flow, same Cedar checks) or reject an agent proposal (R32). */
export function useDecideProposal() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (v: { id: string; accept: boolean }) => {
      const opts = { path: { proposal_id: v.id } };
      return v.accept ? ok(sdk.acceptProposal(opts)) : ok(sdk.rejectProposal(opts));
    },
    onSuccess: (r, v) => {
      qc.setQueryData<AgentProposal[]>(keys.agentProposals(s.wsId()!), (l = []) =>
        l.filter((p) => p.id !== v.id),
      );
      if (!v.accept) return void toast.success(t("sync.done.proposalRejected"));
      qc.invalidateQueries({ queryKey: keys.agents(s.wsId()!) });
      qc.invalidateQueries({ queryKey: oceKeys.status(s.wsId()!) }); // the new agent's OCE badge
      // Like a save: created here, OCE takes it when it is back (R90).
      if ((r as Agent).oce?.synced === false) toast.info(t("agentForm.oce.pending"));
      else toast.success(t("sync.done.agentCreated"));
    },
    // Accepting creates the agent in OCE too (R90): oce-svc's own sentence on why it did not, when it sent one.
    onError: (e) => {
      const said = oceSentence(e);
      if (said) toast.error(t("sync.failed.proposal"), { description: said });
      else failed(t("sync.failed.proposal"), e);
    },
  }));
}

/**
 * Create or update an agent (R46, R90): `PUT /agents`. Cedar decides who may (agent managers anywhere, team
 * owners on their own teams for agents they created); the form shows errors inline, so no error toast here.
 */
export function useSaveAgent() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (body: AgentIn) => ok(sdk.saveAgent({ body })),
    onSuccess: ({ oce, ...a }, body) => {
      const ws = s.wsId()!;
      qc.setQueryData<Agent[]>(keys.agents(ws), (l = []) =>
        l.some((x) => x.user.id === a.user.id) ? l.map((x) => (x.user.id === a.user.id ? a : x)) : [...l, a],
      );
      // The server has the final say; the OCE badges follow the save.
      void qc.invalidateQueries({ queryKey: keys.agents(ws) });
      void qc.invalidateQueries({ queryKey: oceKeys.status(ws) });
      void qc.invalidateQueries({ queryKey: oceKeys.designer(ws) }); // "May design new agents" may have changed
      void qc.invalidateQueries({ queryKey: keys.agentDetail(a.user.agent_key ?? body.key) });
      // An edit OCE did not take yet is saved anyway; the server's sync finishes it later.
      if (oce?.synced === false) toast.info(t("agentForm.oce.pending"));
      else toast.success(t("sync.done.agentSaved", a.user.name));
    },
  }));
}
