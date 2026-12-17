import { createJSONStorage, persist, type PersistStorage } from "zustand/middleware";
import { createStore } from "zustand/vanilla";
import { toSolid } from "./solid";

/**
 * UI preferences (R15, R61, R62): theme, language, density, realtime transport, list columns.
 * Saved in localStorage under the key the old Solid store used; index.html reads theme + lang from it
 * before first paint, so keep `{ state: { theme, lang } }` in that shape.
 */
export type Theme = "light" | "dark" | "system";
export type Lang = "en" | "ja";
export type Prefs = {
  theme: Theme;
  lang: Lang;
  density: "compact" | "comfortable";
  realtime: "ws" | "sse";
  defaultLayout: "list" | "board";
  columns: { estimate: boolean; labels: boolean; assignee: boolean; project: boolean; updated: boolean };
  /** open: desktop sidebar shown (Cmd/Ctrl+B); collapsedTeams: team ids folded in the sidebar tree. */
  sidebar: { favorites: boolean; teams: boolean; open: boolean; collapsedTeams: string[] };
  /**
   * Board / list layout per scope (R85): "project:<id>" or "view:<id>" (`workScope` in lib/workFilter),
   * "team:<id>" (the team issues page).
   */
  layouts: Record<string, WorkLayout>;
};
export type WorkLayout = "board" | "list";
export type ColumnKey = keyof Prefs["columns"];

export const PREFS_KEY = "doublea.ui";
const DEFAULTS: Prefs = {
  theme: "system",
  lang: /^ja\b/i.test(navigator.language) ? "ja" : "en",
  density: "compact",
  realtime: "ws",
  defaultLayout: "list",
  columns: { estimate: true, labels: true, assignee: true, project: false, updated: true },
  sidebar: { favorites: true, teams: true, open: true, collapsedTeams: [] },
  layouts: {},
};

type Saved = { state: Prefs; version: number };
const oneOf = <T extends string>(v: unknown, ok: readonly T[], fallback: T): T =>
  ok.includes(v as T) ? (v as T) : fallback;
/** Only "board" / "list" entries survive: anything else in storage is dropped, not trusted. */
const layoutsOf = (v: unknown): Record<string, WorkLayout> =>
  v && typeof v === "object" && !Array.isArray(v)
    ? Object.fromEntries(Object.entries(v).filter(([, l]) => l === "board" || l === "list"))
    : {};
// undefined when storage is blocked (Safari "Block All Cookies", some private modes): run in memory.
const json = createJSONStorage<Prefs>(() => localStorage);
const storage: PersistStorage<Prefs> | undefined = json && {
  ...json,
  // The old store saved bare JSON (no {state, version} envelope): read it as version 0 so it migrates.
  getItem: (name) => {
    const v = json.getItem(name) as Partial<Saved> | null; // sync for localStorage
    return v && !("state" in v && "version" in v)
      ? { state: v as unknown as Prefs, version: 0 }
      : (v as Saved | null);
  },
};

export const prefsStore = createStore<Prefs>()(
  persist(() => DEFAULTS, {
    name: PREFS_KEY,
    version: 1,
    storage,
    // v0 → v1: same fields minus `lang`, and realtime defaulted to "sse"; merge() fills the gaps.
    migrate: (old, version) => {
      const p = (old ?? {}) as Partial<Prefs>;
      return (version === 0 && p.realtime === "sse" ? { ...p, realtime: "ws" } : p) as Prefs;
    },
    // One level deep, so keys added later to columns/sidebar get their defaults. Choices are checked: an
    // unknown lang (devtools, an older or newer build) would break i18n at boot on every load, and a
    // collapsedTeams that is not a list would break the sidebar.
    merge: (saved, cur) => {
      const s = (saved ?? {}) as Partial<Prefs>;
      const sidebar = { ...cur.sidebar, ...s.sidebar };
      return {
        ...cur,
        ...s,
        theme: oneOf(s.theme, ["light", "dark", "system"], cur.theme),
        lang: oneOf(s.lang, ["en", "ja"], cur.lang),
        density: oneOf(s.density, ["compact", "comfortable"], cur.density),
        realtime: oneOf(s.realtime, ["ws", "sse"], cur.realtime),
        defaultLayout: oneOf(s.defaultLayout, ["list", "board"], cur.defaultLayout),
        columns: { ...cur.columns, ...s.columns },
        sidebar: Array.isArray(sidebar.collapsedTeams) ? sidebar : { ...sidebar, collapsedTeams: [] },
        layouts: layoutsOf(s.layouts),
      };
    },
  }),
);

// Another tab changed a preference: take it here too.
addEventListener("storage", (e) => e.key === PREFS_KEY && void prefsStore.persist.rehydrate());

/** Reactive, read-only: `prefs.theme`, `prefs.columns.labels`. */
export const prefs = toSolid(prefsStore);
export const setPrefs = (patch: Partial<Omit<Prefs, "columns" | "sidebar" | "layouts">>) =>
  prefsStore.setState(patch);
export const setColumn = (k: ColumnKey, on: boolean) =>
  prefsStore.setState((s) => ({ columns: { ...s.columns, [k]: on } }));
export const setSidebar = (k: "favorites" | "teams" | "open", on: boolean) =>
  prefsStore.setState((s) => ({ sidebar: { ...s.sidebar, [k]: on } }));
/** Fold or unfold one team in the sidebar tree. */
export const toggleTeam = (id: string) =>
  prefsStore.setState((s) => {
    const folded = s.sidebar.collapsedTeams;
    const next = folded.includes(id) ? folded.filter((x) => x !== id) : [...folded, id];
    return { sidebar: { ...s.sidebar, collapsedTeams: next } };
  });
/** Remember the work board layout of one scope ("project:<id>", "view:<id>"). */
export const setLayout = (scope: string, l: WorkLayout) =>
  prefsStore.setState((s) => ({ layouts: { ...s.layouts, [scope]: l } }));
/** The scope's work board layout; "board" until one is picked. Reactive in JSX and effects. */
export const layoutOf = (scope: string): WorkLayout => prefs.layouts[scope] ?? "board";
