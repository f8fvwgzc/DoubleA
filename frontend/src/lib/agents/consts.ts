/* Agent constants with no imports: chat types and the router use them without pulling in queries. */

/** Where agents are created (R82): the agents card on /organization. */
export const AGENTS_SETUP = "/organization#org-agents-title";

/**
 * No agent chosen: the server picks the workspace's first agent that fits the work (R89), or answers 409
 * "create an agent first". Chat, propose-tasks and run-task take it; live voice and `POST /runs` need a real key.
 */
export const AUTO_AGENT = "";
