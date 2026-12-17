import { createQuery } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { useSession } from "~/lib/session";

/*
 * OpenClaw Enterprise state for the agents UI (R90). The SDK leaves `GET /agentic/status` untyped (a dict), so
 * its shape is written out here, as work-svc relays oce-svc's `system.status`.
 */

/** Where an agent is in OCE: not there now, there but stopped, starting, running, or failed to start. */
export type OceState = "absent" | "stopped" | "deploying" | "running" | "failed";

/**
 * One active agent of the workspace, as `GET /agentic/status` lists it. Left out, as the UI does not use them:
 * agent_id, namespace_id, error, in_flight (its running runs), last_used_at.
 */
export type AgentOceStatus = {
  key: string;
  name: string;
  model: string | null;
  effort: string | null;
  state: OceState;
  /** Why it is absent or failed, worded for people (e.g. "Set up OpenAI first"). */
  reason: string | null;
  revision: string | null;
  /** This agent in the OCE Console; null while it has no OCE Agent (state absent). */
  console_url: string | null;
};

/** `GET /api/v1/agentic/status`. Fields the UI does not use (occ_url, health, models) are left out. */
export type AgenticStatus = {
  oce: {
    connected: boolean;
    /** The Console's Agents page, on the workspace's Namespace when it has one. Shown only while connected. */
    console_url: string | null;
    namespace: { id: string; name: string } | null;
  };
  slots: { max: number; running: number };
  agents: AgentOceStatus[];
};

/** Not persisted (the third key part is in persist.ts's agentic list): OCE state is live, never restored. */
export const oceKeys = {
  status: (ws: string) => ["ws", ws, "agent", "status"] as const,
  designer: (ws: string) => ["ws", ws, "agent-proposals", "designer"] as const,
};

const POLL_MS = 3000;

/**
 * The workspace's OCE state. Polls every 3 s while an agent is starting (a deploy takes about a minute), and
 * otherwise only refetches when something invalidates it (a save, a disable, a chat that started an agent).
 */
export function useAgenticStatus(ws: () => string | null | undefined) {
  const s = useSession();
  return createQuery(() => ({
    queryKey: oceKeys.status(ws() ?? ""),
    queryFn: () => ok(sdk.status()) as Promise<unknown> as Promise<AgenticStatus>,
    enabled: !!ws() && s.agentic() && s.can("agent.use"),
    refetchInterval: (q: { state: { data?: AgenticStatus } }) =>
      q.state.data?.agents.some((a) => a.state === "deploying") ? POLL_MS : false,
  }));
}

/**
 * The agent that may design agents (R90: an admin ticked "May design new agents"), for "Ask" on
 * /organization. None → 409 with the server's text ("No agent may design agents yet: …"): no retry.
 */
export function useDesigner(ws: () => string | null | undefined) {
  const s = useSession();
  return createQuery(() => ({
    queryKey: oceKeys.designer(ws() ?? ""),
    queryFn: () => ok(sdk.designer()),
    enabled: !!ws() && s.agentic() && s.can("agent.use"),
    retry: false,
  }));
}
