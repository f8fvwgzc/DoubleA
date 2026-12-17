import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Team, TeamCreate, TeamUpdate } from "../types";

/**
 * `row` in a cached list: replaces the row with its id (realtime may have delivered it first), else goes
 * last. An unloaded list stays unloaded, so a partial list never looks fresh.
 */
export const withRow = <T extends { id: string }>(list: T[] | undefined, row: T): T[] | undefined =>
  list && (list.some((x) => x.id === row.id) ? list.map((x) => (x.id === row.id ? row : x)) : [...list, row]);

/**
 * Create a team (R81). Any workspace member may; the creator becomes its owner. Not optimistic: the
 * server picks the id and may refuse the key (409), so the dialog shows a pending state and maps errors.
 * Resolves once the team list and `me` (the new owner role) are fresh, so the UI is right on arrival.
 */
export function useCreateTeam() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (body: TeamCreate) => ok(sdk.createTeam({ path: { ws_id: s.wsId()! }, body })),
    onSuccess: async (team: Team) => {
      qc.setQueryData<Team[]>(keys.teams(team.workspace_id), (l) => withRow(l, team));
      await Promise.all([
        qc.invalidateQueries({ queryKey: keys.teams(team.workspace_id) }),
        qc.invalidateQueries({ queryKey: ["me"] }),
      ]);
    },
  }));
}

/** Rename, describe or recolor a team (R83, Cedar `team.update`). The key never changes. */
export function useUpdateTeam() {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationFn: (v: { id: string; body: TeamUpdate }) =>
      ok(sdk.updateTeam({ path: { team_id: v.id }, body: v.body })),
    onSuccess: async (team: Team) => {
      qc.setQueryData<Team[]>(keys.teams(team.workspace_id), (l) => withRow(l, team));
      await qc.invalidateQueries({ queryKey: keys.teams(team.workspace_id) });
    },
  }));
}
