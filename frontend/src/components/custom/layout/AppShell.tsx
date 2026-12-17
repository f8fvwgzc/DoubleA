import { createEffect, ErrorBoundary, lazy, onCleanup, Suspense, type ParentProps } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { useNotifications } from "~/api/queries/inbox";
import { useIssues } from "~/api/queries/issues";
import { useCurrentMatches, useNavigate } from "@solidjs/router";
import { useHotkeys } from "~/lib/hotkeys";
import { LookupProvider } from "~/lib/lookup";
import { usePageMeta, useUnreadCount } from "~/lib/page-meta";
import { startRealtime } from "~/lib/realtime";
import { useSession } from "~/lib/session";
import { Agentic } from "../common/Agentic";
import { NewIssueDialog, openNewIssue } from "../issue/NewIssueDialog";
import { CreateProjectDialog } from "../project/CreateProjectDialog";
import { CreateTeamDialog } from "../team/CreateTeamDialog";
import { TeamSettingsDialog } from "../team/settings/TeamSettingsDialog";
import { RouteBoundary } from "./RouteBoundary";
import { Sidebar, SidebarInset } from "./Sidebar";
import { SidebarProvider } from "./sidebar/context";
import { TopBar } from "./TopBar";

// Agentic panels load only inside <Agentic>, so NON_AGENTIC users never download chat, voice or runs code.
const ChatSidebar = lazy(() => import("../agentic/ChatSidebar").then((m) => ({ default: m.ChatSidebar })));
const RunDrawer = lazy(() => import("../runs/RunDrawer").then((m) => ({ default: m.RunDrawer })));

/**
 * Focus is in a dialog (Create team / project, New issue) or an open menu / list: "c" and "/" belong to
 * it, so they must not open another dialog on top or navigate behind it.
 */
const inLayer = (e: KeyboardEvent) =>
  e.target instanceof Element &&
  !!e.target.closest("[role=dialog], [role=alertdialog], [role=menu], [role=listbox]");

/**
 * Workspace app frame (shadcn inset sidebar): sidebar, header, page, optional run drawer + agent chat.
 * Owns the realtime connection. The page sits in its own boundary, so the frame stays while a page
 * loads or fails; only the page area scrolls.
 */
export function AppShell(props: ParentProps) {
  const s = useSession();
  const qc = useQueryClient();
  const notes = useNotifications(s.wsId);
  useIssues(s.wsId); // warm the local-first issue list once for every page
  const unread = () => notes.data?.filter((n) => !n.read_at).length ?? 0;
  useUnreadCount(unread); // "(3) Inbox · DoubleA" in the browser tab
  // Fallback tab title from the route (`info.title` in routes.tsx); the page's usePageMeta() stacks on top.
  const matches = useCurrentMatches();
  usePageMeta(() => {
    const title = matches().at(-1)?.route.info?.title as (() => string) | undefined;
    return { title: title?.() ?? "DoubleA", crumbs: [] };
  });
  createEffect(() => {
    const ws = s.wsId();
    if (!ws) return;
    const stop = startRealtime(qc, ws);
    onCleanup(stop);
  });
  const navigate = useNavigate();
  useHotkeys({
    c: (e) => !s.readOnly() && !inLayer(e) && openNewIssue(),
    "/": (e) => !inLayer(e) && navigate("/search"),
  });
  return (
    <LookupProvider>
      <SidebarProvider>
        <div class="flex h-dvh overflow-hidden bg-sidebar text-foreground">
          <Sidebar unread={unread()} />
          <SidebarInset>
            <main class="flex min-w-0 flex-1 flex-col">
              <TopBar />
              <div class="min-h-0 flex-1 overflow-auto">
                <RouteBoundary>{props.children}</RouteBoundary>
              </div>
            </main>
            <Agentic>
              {/* Own boundaries: a slow or failed panel chunk never blanks or breaks the page. */}
              <ErrorBoundary fallback={(e) => void console.error(e)}>
                <Suspense>
                  <RunDrawer />
                  <ChatSidebar />
                </Suspense>
              </ErrorBoundary>
            </Agentic>
          </SidebarInset>
        </div>
        <NewIssueDialog />
        <CreateTeamDialog />
        <TeamSettingsDialog />
        <CreateProjectDialog />
      </SidebarProvider>
    </LookupProvider>
  );
}
