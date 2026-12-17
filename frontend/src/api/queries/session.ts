import { createQuery } from "@tanstack/solid-query";
import { identity, token } from "~/stores/auth";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

export const useConfig = () =>
  createQuery(() => ({
    queryKey: keys.config,
    queryFn: () => ok(sdk.appConfig()),
    staleTime: 5 * 60_000,
    refetchOnMount: "always", // a NON_AGENTIC switch shows on the next page load, not 5 min later
  }));

/** Sign-in providers work-svc has on (`local`, `entra` when Microsoft is set up). Never blocks the form. */
export const useProviders = () =>
  createQuery(() => ({
    queryKey: keys.providers,
    queryFn: () => ok(sdk.providers()),
    staleTime: 60_000,
    retry: false, // a click refetches; offline, a paused retry would keep the button busy until online
  }));

export const useMe = () =>
  createQuery(() => ({
    queryKey: keys.me(identity()), // user|role|workspace: stable across token renewals
    queryFn: () => ok(sdk.me()),
    enabled: !!token(),
    retry: false,
  }));
