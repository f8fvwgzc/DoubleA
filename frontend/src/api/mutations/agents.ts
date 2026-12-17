import { createMutation } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";

/** What the prompt enhancer (R36) suggests. Nothing is saved: the person reviews it in the form. */
export type Enhanced = {
  key?: string | null;
  name?: string | null;
  description?: string;
  profile: Record<string, unknown>;
  skills?: string[];
  harness?: string;
  body?: string;
  diff?: string;
};

/**
 * "Improve with AI": a rough description → a structured profile (`POST /agents/enhance-prompt`). Costs
 * model tokens, so only agent managers and team owners may; the form shows a refusal inline.
 */
export const useEnhancePrompt = () =>
  createMutation(() => ({
    mutationFn: (body: { description: string; name?: string; key?: string }) =>
      ok(sdk.enhancePrompt({ body })) as Promise<Enhanced>,
  }));
