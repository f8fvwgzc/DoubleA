import { createEffect, createRoot, createSignal } from "solid-js";
import { prefs, setPrefs } from "~/stores/prefs";

/*
 * Light/dark (R61). The no-flash script in index.html sets the same class, color-scheme and
 * theme-color from localStorage "doublea.ui" before first paint; startTheme() keeps them in step after.
 */
const media = matchMedia("(prefers-color-scheme: dark)");
const [systemDark, setSystemDark] = createSignal(media.matches);
media.addEventListener("change", (e) => setSystemDark(e.matches));

/** Browser UI color (Safari tab bar, Android status bar): the page background of each theme. */
const THEME_COLOR = { light: "#ffffff", dark: "#0a0a0a" } as const;

/** The theme on screen now: the saved one, or the OS one when the pref is "system". Reactive. */
export const resolvedTheme = (): "light" | "dark" =>
  prefs.theme === "system" ? (systemDark() ? "dark" : "light") : prefs.theme;

/** Flip what is on screen; from "system" this picks the opposite of the OS theme. */
export const toggleTheme = () => setPrefs({ theme: resolvedTheme() === "dark" ? "light" : "dark" });

function apply(theme: "light" | "dark", initial: boolean) {
  const root = document.documentElement;
  // Without this, every element with a color transition fades at its own pace (see .theme-switching).
  if (!initial) root.classList.add("theme-switching");
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
  for (const m of document.querySelectorAll('meta[name="theme-color"]'))
    m.setAttribute("content", THEME_COLOR[theme]);
  if (initial) return;
  void getComputedStyle(root).colorScheme; // flush styles while transitions are off
  setTimeout(() => root.classList.remove("theme-switching"), 0);
}

/** Applies light/dark from prefs.theme; "system" follows OS changes live. Called once from main.tsx. */
export function startTheme() {
  createRoot(() => {
    let first = true;
    createEffect(() => {
      apply(resolvedTheme(), first);
      first = false;
    });
  });
}
