import { ApiError } from "~/api/client";
import { oceSentence } from "~/api/mutations/feedback";
import { zAgentIn } from "~/api/gen/zod.gen";
import type { AgentIn } from "~/api/types";
import { check, serverErrors, type Checked, type FieldErrors } from "~/lib/form";
import { toProfile, type AgentValues } from "./agentDraft";

/*
 * The agent form's save (R46, R90). Imports zod through ~/lib/form: only the form dialog uses this file.
 */

/**
 * The checked `PUT /agents` body, with the R90 model and effort (null = workspace default). Only agent managers
 * send `can_propose_agents` (anyone else gets 403 for it); for others it is left out and the server keeps it.
 * "+ New agent" sends `create: true`, so a key that exists (an agent this person cannot see, or a disabled one)
 * gets 409 instead of being overwritten; Edit, and saving a disabled agent to enable it, send nothing.
 */
export function agentBody(
  v: AgentValues,
  teamIds: string[],
  admin: boolean,
  create: boolean,
): Checked<AgentIn> {
  return check(zAgentIn, {
    key: v.key.trim(),
    name: v.name.trim(),
    description: v.description.trim(),
    harness_key: v.harness_key,
    skills: v.skills,
    team_ids: teamIds,
    profile: toProfile(v),
    model: v.model,
    effort: v.model ? v.effort : null,
    ...(admin ? { can_propose_agents: v.can_propose_agents } : {}),
    ...(create ? { create: true } : {}),
  });
}

/** ApiError's message when the answer had no `detail` (src/api/client.ts). */
const NO_DETAIL = "Request failed";

/**
 * Save errors for the form, in the server's words when it sends them:
 * - 409 on a create: the key is taken ("'<key>' is taken: pick another key"), shown at the key;
 * - 503 with oce-svc's own sentence on why OpenClaw Enterprise did not take the agent (oceSentence);
 * - anything else (a 503 that never reached oce-svc included) as serverErrors words it.
 */
export function saveErrors(e: unknown, create: boolean): FieldErrors {
  const said = oceSentence(e);
  if (said) return { _form: said };
  const taken = e instanceof ApiError && e.status === 409 && e.message && e.message !== NO_DETAIL;
  if (create && taken && !Object.keys(e.fields).length) return { key: e.message };
  return serverErrors(e);
}
