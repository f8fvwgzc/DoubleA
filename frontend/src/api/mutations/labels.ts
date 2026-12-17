import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import type { LabelUpdate, TeamLabelIn } from "../gen/types.gen";
import { keys } from "../keys";

/** A team's own labels (R83): create, rename or recolor, delete (it comes off its issues). */
export function useTeamLabelWrites(team: () => string) {
  const qc = useQueryClient();
  const s = useSession();
  const fresh = async (issues = false) => {
    const ws = s.wsId() ?? "";
    await Promise.all([
      qc.invalidateQueries({ queryKey: keys.teamLabels(team()) }),
      qc.invalidateQueries({ queryKey: keys.labels(ws) }),
      issues && qc.invalidateQueries({ queryKey: keys.issues(ws) }),
    ]);
  };
  return {
    create: createMutation(() => ({
      mutationFn: (body: TeamLabelIn) => ok(sdk.createTeamLabel({ path: { team_id: team() }, body })),
      onSuccess: () => fresh(),
    })),
    update: createMutation(() => ({
      mutationFn: (v: { id: string; body: LabelUpdate }) =>
        ok(sdk.updateLabel({ path: { label_id: v.id }, body: v.body })),
      onSuccess: () => fresh(true),
    })),
    remove: createMutation(() => ({
      mutationFn: (id: string) => ok(sdk.deleteLabel({ path: { label_id: id } })),
      onSuccess: () => fresh(true),
    })),
  };
}
