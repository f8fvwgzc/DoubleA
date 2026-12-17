import { onMount, Show } from "solid-js";
import { Languages, Moon, Sun } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { lang, preloadLang, setLang, t, type Lang } from "~/i18n";
import { resolvedTheme, toggleTheme } from "~/lib/theme";
import { cn } from "~/lib/utils";

/** Each language's name in its own script: the button shows the one it switches to. */
const NAME: Record<Lang, string> = { en: "EN", ja: "日本語" };
const nextLang = (): Lang => (lang() === "ja" ? "en" : "ja");
/** Japanese text chunk + font CSS, then the kana font file (one ~80 KB file covers kana and 、。). */
const warmJa = () =>
  void preloadLang("ja").then(() => document.fonts?.load('1em "Noto Sans JP Variable"', "あア、。"));
const themeLabel = () => (resolvedTheme() === "dark" ? t("common.theme.toLight") : t("common.theme.toDark"));

/** Light ↔ dark. The icon shows the current theme and turns in when it changes. */
export function ThemeToggle(props: { class?: string }) {
  let mounted = false;
  onMount(() => (mounted = true));
  // Read once per icon (Show recreates it), so the first paint doesn't spin.
  const spin = () =>
    mounted ? "animate-in fade-in-0 spin-in-90 zoom-in-50 duration-300 motion-reduce:animate-none" : "";
  return (
    <Button
      variant="ghost"
      size="icon"
      class={cn("size-8 text-muted-foreground hover:text-foreground", props.class)}
      aria-label={themeLabel()}
      title={themeLabel()}
      onClick={toggleTheme}
    >
      <Show when={resolvedTheme() === "dark"} fallback={<Sun class={spin()} />}>
        <Moon class={spin()} />
      </Show>
    </Button>
  );
}

/**
 * English ↔ Japanese. Warms the Japanese chunk on hover/focus so the switch is instant. The visible
 * language name is the accessible name (voice control: "click 日本語"); the title adds the hint.
 */
export function LangToggle(props: { class?: string }) {
  return (
    <Button
      variant="ghost"
      size="sm"
      class={cn("h-8 gap-1.5 px-2 text-xs text-muted-foreground hover:text-foreground", props.class)}
      title={t("common.language.switch")}
      onPointerEnter={warmJa}
      onFocus={warmJa}
      onClick={() => setLang(nextLang())}
    >
      <Languages />
      <span lang={nextLang()} class="min-w-[3em] text-center">
        {NAME[nextLang()]}
      </span>
    </Button>
  );
}

/** Theme + language, one row of same-height buttons (sign-in page and app header). */
export function PrefsToggles(props: { class?: string }) {
  return (
    <div class={cn("flex items-center gap-1", props.class)}>
      <LangToggle />
      <ThemeToggle />
    </div>
  );
}
