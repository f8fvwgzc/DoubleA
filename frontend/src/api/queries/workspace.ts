import { createQuery } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

type Ws = () => string | null | undefined;
const path = (ws: Ws) => ({ path: { ws_id: ws()! } });

export const useTeams = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.teams(ws() ?? ""),
    queryFn: () => ok(sdk.listTeams(path(ws))),
    enabled: !!ws(),
  }));

export const useProjects = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.projects(ws() ?? ""),
    queryFn: () => ok(sdk.listWorkspaceProjects(path(ws))),
    enabled: !!ws(),
  }));

export const useMembers = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.members(ws() ?? ""),
    queryFn: () => ok(sdk.listMembers(path(ws))),
    enabled: !!ws(),
    staleTime: 5 * 60_000,
  }));

export const useLabels = (ws: Ws) =>
  createQuery(() => ({
    queryKey: keys.labels(ws() ?? ""),
    queryFn: () => ok(sdk.listLabels(path(ws))),
    enabled: !!ws(),
    staleTime: 5 * 60_000,
  }));

/** A team's iterations (work-svc renamed cycles → iterations). */
export const useIterations = (team: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.iterations(team() ?? ""),
    queryFn: () => ok(sdk.listIterations({ path: { team_id: team()! } })),
    enabled: !!team(),
  }));

/** The team's cadence (R84) and the periods it gives. */
export const useIterationSettings = (team: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.iterationSettings(team() ?? ""),
    queryFn: () => ok(sdk.getIterationSettings({ path: { team_id: team()! } })),
    enabled: !!team(),
  }));

/** The team's own labels first, then the workspace labels (team_id null), each with its issue count. */
export const useTeamLabels = (team: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.teamLabels(team() ?? ""),
    queryFn: () => ok(sdk.listTeamLabels({ path: { team_id: team()! } })),
    enabled: !!team(),
  }));

export const useTeamMembers = (team: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.teamMembers(team() ?? ""),
    queryFn: () => ok(sdk.listTeamMembers({ path: { team_id: team()! } })),
    enabled: !!team(),
  }));
