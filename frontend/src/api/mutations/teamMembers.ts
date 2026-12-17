import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import type { TeamRole } from "../gen/types.gen";
import { keys } from "../keys";

/**
 * Team membership (R83): add a workspace member, switch Owner/Member, remove. Not optimistic: the server
 * keeps the last owner (409). Refreshes the member list, the team list and `me` (my own role may change),
 * and projects (removal also drops the team's project memberships).
 */
export function useTeamMemberWrites(team: () => string) {
  const qc = useQueryClient();
  const s = useSession();
  const fresh = async () => {
    const ws = s.wsId() ?? "";
    await Promise.all([
      qc.invalidateQueries({ queryKey: keys.teamMembers(team()) }),
      qc.invalidateQueries({ queryKey: keys.teams(ws) }),
      qc.invalidateQueries({ queryKey: keys.projects(ws) }),
      qc.invalidateQueries({ queryKey: ["me"] }),
    ]);
  };
  return {
    put: createMutation(() => ({
      mutationFn: (body: { user_id: string; role: TeamRole }) =>
        ok(sdk.inviteToTeam({ path: { team_id: team() }, body })),
      onSuccess: () => fresh(),
    })),
    remove: createMutation(() => ({
      mutationFn: (userId: string) => ok(sdk.removeFromTeam({ path: { team_id: team(), user_id: userId } })),
      onSuccess: () => fresh(),
    })),
  };
}
