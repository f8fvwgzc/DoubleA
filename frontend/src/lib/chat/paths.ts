/**
 * Where chats live in the app (R85): the agent page is `/agent`, a chat `/agent/<convoId>`. The id in the URL
 * is the chat's number (counted per person per workspace), never its UUID (R79). Old `/agents…` links
 * redirect (pages/AgentsRedirect.tsx). The router matches these paths case-insensitively, and so do these tests.
 */
export const AGENT_PATH = "/agent";

/** A chat's address; a chat with no number yet (its first reply has not started) has none but the page's. */
export const chatPath = (n: number | undefined) => (n ? `${AGENT_PATH}/${n}` : AGENT_PATH);

/** The agent page or a chat on it, under the new or the old address. */
export const onAgentPage = (pathname: string) => /^\/agents?(\/|$)/i.test(pathname);

/** The agent page with no chat open. */
export const onAgentHome = (pathname: string) => /^\/agent\/?$/i.test(pathname);

/** The chat number in the route's `convoId`, or undefined (no chat, or not a number). */
export const convoNumber = (convoId: string | undefined) =>
  convoId === undefined ? undefined : Number(convoId);

/** A number a chat can have (the server counts from 1): fetch or open nothing else. */
export const isChatNumber = (n: number | undefined): n is number => Number.isInteger(n) && n! > 0;

/** The chat number in a pathname outside the route (`/agent/<n>`), or undefined. */
export const pathNumber = (pathname: string) => convoNumber(/^\/agent\/([^/]+)\/?$/i.exec(pathname)?.[1]);
