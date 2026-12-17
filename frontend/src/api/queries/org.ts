import { createQuery } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

type Ws = () => string | null | undefined;
const path = (ws: Ws) => ({ path: { ws_id: ws()! } });

/** Organization settings (workspace_admin only): which secrets are set, never their values. */
export const useOrgSettings = (ws: Ws, enabled: () => boolean) =>
  createQuery(() => ({
    queryKey: keys.orgSettings(ws() ?? ""),
    queryFn: () => ok(sdk.getSettings(path(ws))),
    enabled: !!ws() && enabled(),
    refetchOnMount: "always", // admins expect what was just saved, not the persisted copy
  }));

/** Connected repositories; status moves pending → indexing → ready through realtime events. */
export const useRepositories = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.repos(ws() ?? ""),
    queryFn: () => ok(sdk.listRepositories(path(ws))),
    enabled: !!ws(),
  }));

export type RepoOverview = {
  full_name?: string;
  head_sha?: string;
  languages?: { language: string; files: number; lines: number }[];
  definitions?: Record<string, number>;
  communities?: { name: string; size: number; files: number; cohesion: number }[];
  insights?: Record<string, { title: string; why: string }[]>;
};

/** Graph report from context-svc: communities, core abstractions, bridges, cycles, questions. */
export const useRepoOverview = (repo: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.repoOverview(repo() ?? ""),
    queryFn: async () => (await ok(sdk.repositoryOverview({ path: { repo_id: repo()! } }))) as RepoOverview,
    enabled: !!repo(),
    staleTime: 60_000,
  }));
