import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Project, ProjectCreate } from "../types";
import { withRow } from "./teams";

/**
 * Create a project in a team (R81): the team's owner or a workspace admin. Not optimistic (the server
 * picks the id and slug); the new row goes into the workspace list at once, then the list refetches.
 */
export function useCreateProject() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (v: { teamId: string; body: ProjectCreate }) =>
      ok(sdk.createProject({ path: { team_id: v.teamId }, body: v.body })),
    onSuccess: (project: Project) => {
      const ws = s.wsId();
      if (!ws) return;
      qc.setQueryData<Project[]>(keys.projects(ws), (l) => withRow(l, project));
      void qc.invalidateQueries({ queryKey: keys.projects(ws) });
    },
  }));
}
