import { createQuery, useQueryClient } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import { RUN_ACTIVE, type Agent, type AgentProposal, type Run } from "../types";

type Ws = () => string | null | undefined;

/** Agents of the workspace (they are members, R23). Disabled ones stay listed with `is_active: false`. */
export const useAgents = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.agents(ws() ?? ""),
    queryFn: (): Promise<Agent[]> => ok(sdk.listAgents()),
    enabled: !!ws(),
  }));

/**
 * Runs the caller may see, newest first: all of the workspace, or one issue's. Runs live in oce-svc and
 * send no realtime sync events, so the list polls while one of them is still active.
 */
export const useRuns = (ws: Ws, issueId?: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.runs(ws() ?? "", issueId?.()),
    queryFn: () => ok(sdk.listRuns({ query: { issue_id: issueId?.() } })) as Promise<Run[]>,
    enabled: !!ws() && (!issueId || !!issueId()),
    refetchInterval: (q: { state: { data?: Run[] } }) =>
      q.state.data?.some((r) => RUN_ACTIVE.includes(r.status)) ? 5_000 : false,
  }));

/** One run by its internal id: status, model, output, result and its pending approvals. */
export const runQuery = (id: string) => ({
  queryKey: keys.run(id),
  queryFn: () => ok(sdk.getRun({ path: { run_id: id } })) as Promise<Run>,
  retry: false,
});

export const useRun = (id: () => string | undefined) =>
  createQuery(() => ({ ...runQuery(id() ?? ""), enabled: !!id() }));

/** Which run has this public number (R79)? The answer is the whole run, so it also fills `useRun`'s cache. */
export function useRunByNumber(ws: Ws, n: () => number | undefined) {
  const qc = useQueryClient();
  return createQuery(() => ({
    queryKey: keys.runNumber(ws() ?? "", n() ?? 0),
    queryFn: async (): Promise<RunRef> => {
      const run = (await ok(sdk.getRunByNumber({ path: { number: n()! } }))) as Run;
      qc.setQueryData(keys.run(run.id), run);
      return run;
    },
    enabled: !!ws() && !!n(),
    retry: false,
    staleTime: Infinity,
  }));
}

export type RunRef = Pick<Run, "id" | "number">;

/** Agent proposals that wait for a person (R32; parked under R89, so usually none). */
export const useAgentProposals = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.agentProposals(ws() ?? ""),
    queryFn: () => ok(sdk.listProposals({ query: { status: "pending" } })) as Promise<AgentProposal[]>,
    enabled: !!ws(),
  }));

export type Skill = { key: string; name: string; description?: string };

/** Skills an agent can be given (oce-svc registry). */
export const useSkills = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.skills(ws() ?? ""),
    queryFn: () => ok(sdk.listSkills()) as Promise<Skill[]>,
    enabled: !!ws(),
    staleTime: 5 * 60_000,
  }));

/** The tools Cedar allows and denies an agent (R24), shown on its row. */
export const useAgentRules = (ws: Ws, key: () => string, enabled: () => boolean) =>
  createQuery(() => ({
    queryKey: keys.agentRules(ws() ?? "", key()),
    queryFn: () => ok(sdk.agentRules({ path: { key: key() } })),
    enabled: !!ws() && enabled(),
  }));

/** One agent with its registry fields (description, harness, skills, profile): the edit form starts here. */
export const useAgentDetail = (key: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.agentDetail(key() ?? ""),
    queryFn: () => ok(sdk.getAgent({ path: { key: key()! } })),
    enabled: !!key(),
    staleTime: 0, // the form must start from what is saved now
    refetchOnWindowFocus: false, // the form keeps its first copy anyway
  }));
