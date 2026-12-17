import * as i18n from "@solid-primitives/i18n";
import { createEffect, createResource, createRoot } from "solid-js";
import { prefs, prefsStore, type Lang } from "~/stores/prefs";
import en, { type RawDict } from "./en";

/**
 * UI text in English and Japanese (R62). `t("auth.signIn")`, `t("issues.count", n)`.
 * English is bundled and fills any key Japanese lacks; Japanese loads as its own chunk.
 * The language lives in the prefs store (persisted, synced across tabs).
 */
export type Dict = i18n.Flatten<RawDict>;
export type { Lang };

const base: Dict = i18n.flatten(en);
const loaders: Record<Lang, () => Dict | Promise<Dict>> = {
  en: () => base, // sync: switching back to English never blinks
  // Japanese text + the Noto Sans JP @font-face rules (~34 KB gz of CSS, kept off the English first paint;
  // Japanese content in the English UI uses the system JP fonts in the stack). Font CSS failing is not fatal.
  ja: () =>
    Promise.all([
      import("./ja"),
      import("@fontsource-variable/noto-sans-jp/wght.css").catch(() => undefined),
    ]).then(
      ([m]) => ({ ...base, ...i18n.flatten(m.default) }) as Dict,
      () => base, // chunk missing (deploy) or offline: stay in English instead of breaking every t()
    ),
};
/** A saved or synced lang this build does not know (an older/newer tab, hand-edited storage) loads English. */
const load = (l: Lang) => (loaders[l] ?? loaders.en)();

const [dict] = createRoot(() => createResource(() => prefs.lang, load, { initialValue: base }));

/** Translate. `.latest` never suspends: the old text stays until the new language is loaded. */
export const t = i18n.translator(() => dict.latest, i18n.resolveTemplate);
export const lang = () => prefs.lang;
export const setLang = (l: Lang) => prefsStore.setState({ lang: l });
/** Warm a language (toggle hover/focus): its text chunk and, for Japanese, the font CSS. */
export const preloadLang = (l: Lang): Promise<unknown> => Promise.resolve(load(l));
/** Resolves once the saved language is loaded: main.tsx awaits it so Japanese users never see English. */
export const langReady = (): Promise<unknown> => Promise.resolve(load(prefs.lang));

// <html lang> follows the text actually shown: font choice for CJK, line breaking, screen readers.
createRoot(() =>
  createEffect(() => {
    document.documentElement.lang = t("lang") ?? "en";
  }),
);
