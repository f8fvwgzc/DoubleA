import { createMutation, createQuery, useQueryClient } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { UserCreate, WorkspaceCreate } from "../types";

/** Platform console data (platform_admin only; Cedar `platform` actions). */
export const useAdminWorkspaces = () =>
  createQuery(() => ({
    queryKey: [...keys.console, "workspaces"],
    queryFn: () => ok(sdk.listWorkspaces()),
  }));

export const useAdminUsers = () =>
  createQuery(() => ({
    queryKey: [...keys.console, "users"],
    queryFn: () => ok(sdk.listUsers()),
  }));

export function useCreateWorkspace() {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationFn: (body: WorkspaceCreate) => ok(sdk.createWorkspace({ body })),
    // WorkspacesPanel shows the success toast and inline (422) errors itself.
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.console }),
  }));
}

export function useCreateUser() {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationFn: (body: UserCreate) => ok(sdk.createUser({ body })),
    // UsersPanel shows the success toast and inline (422) errors itself.
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.console }),
  }));
}
