import { createSignal, For, Match, Show, Switch } from "solid-js";
import { CalendarRange, Info, Tag, Users } from "lucide-solid";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "~/components/ui/dialog";
import { t } from "~/i18n";
import { useLookup } from "~/lib/lookup";
import { BasicSection } from "./BasicSection";
import { IterationsSection } from "./IterationsSection";
import { LabelsSection } from "./LabelsSection";
import { MembersSection } from "./MembersSection";

export type Section = "basic" | "members" | "labels" | "iterations";
const SECTIONS = [
  { id: "basic", icon: Info },
  { id: "members", icon: Users },
  { id: "labels", icon: Tag },
  { id: "iterations", icon: CalendarRange },
] as const;

const [state, setState] = createSignal<{ team: string; section: Section } | null>(null);
/** Opens the team settings dialog (R83) at a section. Mounted once in AppShell. */
export const openTeamSettings = (team: string, section: Section = "basic") => setState({ team, section });
const close = () => setState(null);
const go = (s: Section) => setState((st) => st && { ...st, section: s });

/**
 * Team settings (R83): a left menu (Basic information, Labels, Iterations) and the chosen section. Opened
 * by the sidebar gear and the iterations page; only the team's owner and workspace admins get there.
 */
export function TeamSettingsDialog() {
  const l = useLookup();
  const team = () => {
    const st = state();
    return st ? l.team(st.team) : undefined;
  };
  const section = () => state()?.section ?? "basic";
  return (
    <Dialog open={!!state()} onOpenChange={(o) => !o && close()}>
      <DialogContent class="gap-0 p-0 sm:max-w-3xl">
        <Show when={team()}>
          {(tm) => (
            <div class="grid max-h-[85vh] min-h-[30rem] grid-cols-1 sm:grid-cols-[13rem_minmax(0,1fr)]">
              <nav
                aria-label={t("iterations.settings.nav")}
                class="flex gap-1 overflow-x-auto border-b p-3 sm:flex-col sm:border-r sm:border-b-0"
              >
                <div class="hidden min-w-0 items-center gap-2 px-2 pt-1 pb-3 text-sm font-medium sm:flex">
                  <span
                    aria-hidden="true"
                    class="flex size-5 shrink-0 items-center justify-center rounded text-[10px] font-semibold text-white"
                    style={{ "background-color": tm().color }}
                  >
                    {[...tm().name][0]?.toUpperCase()}
                  </span>
                  <span class="truncate">{tm().name}</span>
                </div>
                <For each={SECTIONS}>
                  {(s) => (
                    <button
                      type="button"
                      aria-current={section() === s.id ? "page" : undefined}
                      class="flex h-8 shrink-0 items-center gap-2 rounded-md px-2 text-sm text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-accent aria-[current=page]:font-medium aria-[current=page]:text-foreground [&_svg]:size-4"
                      onClick={() => go(s.id)}
                    >
                      <s.icon aria-hidden="true" />
                      {t(`iterations.settings.${s.id}`)}
                    </button>
                  )}
                </For>
              </nav>
              <div class="flex min-w-0 flex-col gap-5 overflow-y-auto p-6">
                <div class="flex flex-col gap-1 pr-6">
                  <DialogTitle class="text-lg font-semibold">
                    {t(`iterations.settings.${section()}`)}
                  </DialogTitle>
                  <DialogDescription class="sr-only">
                    {t("iterations.settings.open", tm().name)}
                  </DialogDescription>
                </div>
                <Switch>
                  <Match when={section() === "basic"}>
                    <BasicSection team={tm()} />
                  </Match>
                  <Match when={section() === "members"}>
                    <MembersSection team={tm()} />
                  </Match>
                  <Match when={section() === "labels"}>
                    <LabelsSection team={tm()} />
                  </Match>
                  <Match when={section() === "iterations"}>
                    <IterationsSection team={tm()} onLeave={close} />
                  </Match>
                </Switch>
              </div>
            </div>
          )}
        </Show>
      </DialogContent>
    </Dialog>
  );
}
