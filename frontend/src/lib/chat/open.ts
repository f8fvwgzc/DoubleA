import { createSignal } from "solid-js";

/**
 * Whether the chat side panel is open. Its own tiny module so the top bar can toggle the panel without
 * importing the panel itself (AppShell loads ChatSidebar lazily, inside <Agentic>).
 */
const [chatOpen, setChatOpen] = createSignal(false);
export { chatOpen, setChatOpen };
export const toggleChat = () => setChatOpen((o) => !o);

/**
 * The unsaved chat shown on the Agent page (R82, R85). A chat gets its number, and so its `/agent/<n>`
 * address, only when its first reply starts; until then (or for good, if that first send failed) the page at
 * `/agent` shows the chat named here. Set it to open such a chat (its list row, "Open on the Agent page" in
 * the side panel); New chat clears it.
 */
const [pendingChat, setPendingChat] = createSignal<string>();
export { pendingChat, setPendingChat };
