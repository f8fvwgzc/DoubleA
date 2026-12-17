import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Languages, Laptop, Moon, Sun } from "lucide-solid";
import { DropdownMenuSeparator } from "~/components/ui/dropdown-menu";
import { lang, preloadLang, setLang, t, type Lang } from "~/i18n";
import { prefs, setPrefs, type Theme } from "~/stores/prefs";
import { MenuLabel, MenuRadio } from "./menu-parts";

/** Japanese text chunk + font CSS, then the kana font file, so switching is instant. */
const warmJa = () =>
  void preloadLang("ja").then(() => document.fonts?.load('1em "Noto Sans JP Variable"', "あア、。"));

/** Language and appearance sections of the workspace menu (they replaced the header toggles). */
export function PrefsMenuGroups() {
  return (
    <>
      {/* No rule above Language: it follows Preferences directly, as in the reference menu. */}
      <DM.RadioGroup value={lang()} onChange={(v) => setLang(v as Lang)}>
        <MenuLabel>{t("shell.language")}</MenuLabel>
        <MenuRadio value="en" lang="en" icon={<Languages />} label={t("shell.languageName.en")} />
        <MenuRadio
          value="ja"
          lang="ja"
          icon={<Languages />}
          label={t("shell.languageName.ja")}
          onWarm={warmJa}
        />
      </DM.RadioGroup>
      <DropdownMenuSeparator />
      <DM.RadioGroup value={prefs.theme} onChange={(v) => setPrefs({ theme: v as Theme })}>
        <MenuLabel>{t("shell.appearance")}</MenuLabel>
        <MenuRadio value="light" icon={<Sun />} label={t("shell.theme.light")} />
        <MenuRadio value="dark" icon={<Moon />} label={t("shell.theme.dark")} />
        <MenuRadio value="system" icon={<Laptop />} label={t("shell.theme.system")} />
      </DM.RadioGroup>
    </>
  );
}
