import { prefs } from "~/stores/prefs";

/**
 * UI settings (R15). The state lives in the zustand prefs store (src/stores/prefs.ts); this module keeps
 * the old import path. Change look and behavior here or there, never in components/ui.
 */
export {
  prefs as ui,
  setColumn,
  setPrefs,
  setSidebar,
  toggleTeam,
  type Prefs as UiConfig,
} from "~/stores/prefs";

/** Row height and padding for lists, from the density setting. */
export const rowClass = () => (prefs.density === "compact" ? "h-9" : "h-11");
