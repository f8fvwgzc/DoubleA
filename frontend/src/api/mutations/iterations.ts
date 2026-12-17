import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import type { IterationClose, IterationIn, IterationSettings, IterationUpdate } from "../gen/types.gen";
import { keys } from "../keys";

const id = (iteration_id: string) => ({ path: { iteration_id } });

/**
 * Iteration writes for one team (R84). Not optimistic: the server numbers periods, checks overlaps (409)
 * and re-plans the cadence, so each call refreshes the list (and the issues when some moved).
 */
export function useIterationWrites(team: () => string) {
  const qc = useQueryClient();
  const s = useSession();
  const fresh = async (issues = false) => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: keys.iterations(team()) }),
      qc.invalidateQueries({ queryKey: keys.iterationSettings(team()) }),
      issues && qc.invalidateQueries({ queryKey: keys.issues(s.wsId() ?? "") }),
    ]);
  };
  return {
    create: createMutation(() => ({
      mutationFn: (body: IterationIn) => ok(sdk.createIteration({ path: { team_id: team() }, body })),
      onSuccess: () => fresh(),
    })),
    update: createMutation(() => ({
      mutationFn: (v: { id: string; body: IterationUpdate }) =>
        ok(sdk.updateIteration({ ...id(v.id), body: v.body })),
      onSuccess: () => fresh(),
    })),
    remove: createMutation(() => ({
      mutationFn: (iterationId: string) => ok(sdk.deleteIteration(id(iterationId))),
      onSuccess: () => fresh(true),
    })),
    close: createMutation(() => ({
      mutationFn: (v: { id: string; body: IterationClose }) =>
        ok(sdk.closeIteration({ ...id(v.id), body: v.body })),
      onSuccess: () => fresh(true),
    })),
    save: createMutation(() => ({
      mutationFn: (body: IterationSettings) =>
        ok(sdk.saveIterationSettings({ path: { team_id: team() }, body })),
      onSuccess: () => fresh(),
    })),
  };
}

/** "Periods after change": what saving these settings would give. Saves nothing. */
export const previewIterations = (teamId: string, body: IterationSettings) =>
  ok(sdk.previewIterationSettings({ path: { team_id: teamId }, body }));

/** The browser's IANA time zone: where a team's iteration days start unless it already has one. */
export const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
