import { lazy } from "solid-js";
import { Navigate, type RouteDefinition } from "@solidjs/router";
import { t } from "~/i18n";

/** Fallback tab title while a page loads (or if it sets none); the page's usePageMeta() wins. */
const title = (fn: () => string) => ({ title: fn });

/**
 * Workspace routes. Pages are lazy chunks; data comes from the shared cache, so switching is instant.
 * `info.public`: Root shows the page to everyone, outside the session gate and the app shell.
 */
export const routes: RouteDefinition[] = [
  {
    path: "/auth/callback", // work-svc returns here after Microsoft sign-in (R60)
    component: lazy(() => import("~/pages/AuthCallbackPage")),
    info: { ...title(() => t("auth.callback.title")), public: true },
  },
  {
    // Home is My issues. Its tabs are paths (R85), so "/" and "/my-issues" open the Assigned tab.
    path: ["/", "/my-issues"],
    component: () => <Navigate href="/my-issues/assigned" />,
    info: title(() => t("routes.myIssues")),
  },
  {
    path: "/my-issues/:tab",
    matchFilters: { tab: ["assigned", "created"] },
    component: lazy(() => import("~/pages/MyIssuesPage")),
    info: title(() => t("routes.myIssues")),
  },
  {
    path: "/inbox",
    component: lazy(() => import("~/pages/InboxPage")),
    info: title(() => t("routes.inbox")),
  },
  {
    // All issues at /team/ENG; the Active and Backlog tabs are paths (R85). Static /iterations wins.
    path: "/team/:key/:tab?",
    matchFilters: { tab: ["active", "backlog"] },
    component: lazy(() => import("~/pages/TeamIssuesPage")),
    info: title(() => t("routes.team")),
  },
  {
    path: "/team/:key/iterations",
    component: lazy(() => import("~/pages/IterationsPage")),
    info: title(() => t("iterations.page.title")),
  },
  {
    path: "/projects",
    component: lazy(() => import("~/pages/ProjectsPage")),
    info: title(() => t("routes.projects")),
  },
  {
    // A project's tabs, each its own route (R85); the layout resolves the project and draws the tab bar.
    path: "/project/:id",
    component: lazy(() => import("~/pages/project/ProjectLayout")),
    info: title(() => t("routes.project")),
    children: [
      {
        path: "/",
        component: lazy(() => import("~/pages/project/ProjectOverviewPage")),
        info: title(() => t("project.tabs.overview")),
      },
      {
        // One definition for both paths, so switching between All issues and a saved view keeps the board.
        path: ["/work", "/work/view/:viewId"],
        component: lazy(() => import("~/pages/project/ProjectWorkPage")),
        info: title(() => t("project.tabs.work")),
      },
      {
        path: "/calendar/:month?",
        component: lazy(() => import("~/pages/project/ProjectCalendarPage")),
        info: title(() => t("project.tabs.calendar")),
      },
      {
        path: "/reports",
        component: lazy(() => import("~/pages/project/ProjectReportsPage")),
        info: title(() => t("project.tabs.reports")),
      },
      {
        path: "/retrospective",
        component: lazy(() => import("~/pages/project/ProjectRetroPage")),
        info: title(() => t("project.tabs.retrospective")),
      },
    ],
  },
  {
    path: "/requests",
    component: lazy(() => import("~/pages/RequestsPage")),
    info: title(() => t("routes.requests")),
  },
  {
    path: "/knowledge",
    component: lazy(() => import("~/pages/KnowledgePage")),
    info: title(() => t("routes.knowledge")),
  },
  {
    path: "/compass",
    component: lazy(() => import("~/pages/CompassPage")),
    info: title(() => t("routes.compass")),
  },
  {
    // One definition for both, so opening a task keeps the issue page mounted (R85: the task is a path segment).
    path: ["/issue/:identifier", "/issue/:identifier/task/:task"],
    component: lazy(() => import("~/pages/IssuePage")),
    info: title(() => t("routes.issue")),
  },
  {
    path: "/members",
    component: lazy(() => import("~/pages/MembersPage")),
    info: title(() => t("routes.members")),
  },
  {
    // One definition for both paths, so opening a chat keeps the page (and its list) mounted (R82, R85).
    path: ["/agent", "/agent/:convoId"],
    component: lazy(() => import("~/pages/AgentsPage")),
    info: title(() => t("routes.agents")),
  },
  {
    // The old addresses (before R85): links in messages and bookmarks keep working.
    path: ["/agents", "/agents/:number"],
    component: lazy(() => import("~/pages/AgentsRedirect")),
    info: title(() => t("routes.agents")),
  },
  {
    path: "/settings",
    component: lazy(() => import("~/pages/SettingsPage")),
    info: title(() => t("routes.settings")),
  },
  {
    path: "/organization",
    component: lazy(() => import("~/pages/OrganizationPage")),
    info: title(() => t("routes.organization")),
  },
  {
    path: "/search",
    component: lazy(() => import("~/pages/SearchPage")),
    info: title(() => t("routes.search")),
  },
  // Dev only: preview of the affectUI ports (components/custom/affect)
  ...(import.meta.env.DEV
    ? [
        {
          path: "/dev/affect",
          component: lazy(() => import("~/components/custom/affect/demo/AffectDemoPage")),
        },
      ]
    : []),
  {
    path: "*404",
    component: lazy(() => import("~/pages/NotFound")),
    info: title(() => t("routes.notFound")),
  },
];
