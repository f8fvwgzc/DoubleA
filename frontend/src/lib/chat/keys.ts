/**
 * Query keys of the chat code that other modules must reach without importing it (the realtime client
 * invalidates them). "agent" in the third place keeps them out of the persisted cache (lib/persist.ts).
 */
export const chatKeys = {
  /** GET /agentic/models: the models a chat may pick (R82). */
  models: (ws: string) => ["ws", ws, "agent", "models"] as const,
};
