import { For, Show } from "solid-js";
import { A } from "@solidjs/router";
import { CalendarRange, ChevronDown, Folder, Plus, Settings } from "lucide-solid";
import type { Team } from "~/api/types";
import { t } from "~/i18n";
import { canManageTeam } from "~/lib/iterations";
import { iterationsUrl, projectUrl, teamUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { prefs, toggleTeam } from "~/stores/prefs";
import { openCreateProject } from "../../project/CreateProjectDialog";
import { openCreateTeam } from "../../team/CreateTeamDialog";
import { openTeamSettings } from "../../team/settings/TeamSettingsDialog";

const LABEL_ID = "sidebar-teams-label";
/** Small ghost icon button: muted, stronger on hover/focus. */
const ROW_BTN =
  "flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-foreground/10 hover:text-sidebar-foreground focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4";

/** A row under a team: its Iterations page and its projects. */
const SUB_LINK =
  "flex h-7 min-w-0 items-center gap-2 rounded-md px-2 text-sm outline-none hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted-foreground";
const SUB_ON = "bg-sidebar-accent font-medium text-sidebar-foreground";
const SUB_OFF = "text-sidebar-foreground/80";

type Session = ReturnType<typeof useSession>;
/** Server rule (Cedar member-project-create, R81): any workspace member creates projects in any team; guests never. */
const canAddProject = (s: Session) => !s.readOnly();

/**
 * "Teams" section (R81): a header with "+" to create a team (any workspace member), then each team the
 * user is in, foldable, with its open projects under a guide line and "+" to create a project there.
 */
export function TeamTree() {
  const s = useSession();
  const l = useLookup();
  const teams = () => l.teams().filter((team) => !!team.my_role || s.me()?.role === "workspace_admin");
  const canCreate = () => s.can("team.create") && !s.readOnly();
  // Some rows have "+" and some don't: the others keep its slot so every chevron lines up.
  const reserve = () => teams().length > 0 && canAddProject(s);
  return (
    <Show when={teams().length || canCreate()}>
      <div class="flex flex-col">
        <div class="flex h-8 items-center gap-1 pr-1 pl-2">
          <span id={LABEL_ID} class="flex-1 truncate text-xs font-medium text-muted-foreground">
            {t("shell.teams")}
          </span>
          <Show when={canCreate()}>
            <button
              type="button"
              class={ROW_BTN}
              aria-label={t("shell.createTeam")}
              title={t("shell.createTeam")}
              onClick={() => openCreateTeam()}
            >
              <Plus />
            </button>
          </Show>
        </div>
        <Show when={teams().length}>
          <ul aria-labelledby={LABEL_ID} class="flex flex-col gap-0.5">
            <For each={teams()}>{(team) => <TeamItem team={team} reserve={reserve()} />}</For>
          </ul>
        </Show>
      </div>
    </Show>
  );
}

function TeamItem(props: { team: Team; reserve: boolean }) {
  const s = useSession();
  const l = useLookup();
  const folded = () => prefs.sidebar.collapsedTeams.includes(props.team.id);
  const projects = () => l.projects().filter((p) => p.team_id === props.team.id && p.status !== "canceled");
  const listId = () => `sidebar-team-${props.team.id}`;
  return (
    <li>
      <div class="group/team flex h-8 items-center gap-0.5 rounded-md pr-1 hover:bg-sidebar-accent has-[a[aria-current=page]]:bg-sidebar-accent">
        <A
          href={teamUrl(props.team.key)}
          class="flex h-full min-w-0 flex-1 items-center gap-2 rounded-md px-2 text-sm outline-none hover:text-sidebar-foreground focus-visible:ring-2 focus-visible:ring-ring"
          activeClass="font-medium text-sidebar-foreground"
          inactiveClass="text-sidebar-foreground/80"
        >
          <span
            aria-hidden="true"
            class="flex size-4 shrink-0 items-center justify-center rounded-[4px] text-[9px] leading-none font-semibold text-white"
            style={{ "background-color": props.team.color }}
          >
            {[...props.team.name][0]?.toUpperCase()}
          </span>
          <span class="truncate">{props.team.name}</span>
        </A>
        {/* R83: owner and workspace admins only; on hover or keyboard focus (always on touch screens). */}
        <Show when={canManageTeam(s, props.team)}>
          <button
            type="button"
            class={`${ROW_BTN} pointer-fine:opacity-0 pointer-fine:group-focus-within/team:opacity-100 pointer-fine:group-hover/team:opacity-100`}
            aria-label={t("iterations.settings.open", props.team.name)}
            title={t("iterations.settings.open", props.team.name)}
            onClick={() => openTeamSettings(props.team.id)}
          >
            <Settings />
          </button>
        </Show>
        <button
          type="button"
          class={ROW_BTN}
          aria-expanded={!folded()}
          aria-controls={listId()}
          aria-label={t("shell.toggleTeam", props.team.name)}
          title={t("shell.toggleTeam", props.team.name)}
          onClick={() => toggleTeam(props.team.id)}
        >
          <ChevronDown
            class={`transition-transform duration-200 motion-reduce:transition-none ${folded() ? "-rotate-90" : ""}`}
          />
        </button>
        <Show
          when={canAddProject(s)}
          fallback={
            <Show when={props.reserve}>
              <span aria-hidden="true" class="size-6 shrink-0" />
            </Show>
          }
        >
          <button
            type="button"
            class={ROW_BTN}
            aria-label={t("shell.createProjectIn", props.team.name)}
            title={t("shell.createProjectIn", props.team.name)}
            onClick={() => openCreateProject(props.team.id)}
          >
            <Plus />
          </button>
        </Show>
      </div>
      {/* Folded = hidden, not removed, so the chevron's aria-controls always points at the list. */}
      <div
        id={listId()}
        hidden={folded()}
        class="mx-3.5 mt-0.5 min-w-0 border-l border-sidebar-border px-2 py-0.5"
      >
        <A href={iterationsUrl(props.team.key)} class={SUB_LINK} activeClass={SUB_ON} inactiveClass={SUB_OFF}>
          <CalendarRange />
          <span class="truncate">{t("iterations.page.title")}</span>
        </A>
        <Show
          when={projects().length}
          fallback={
            <p class="flex h-7 items-center px-2 text-xs text-muted-foreground">{t("shell.noProjects")}</p>
          }
        >
          <ul class="flex min-w-0 flex-col gap-0.5">
            <For each={projects()}>
              {(p) => (
                <li>
                  <A href={projectUrl(p)} class={SUB_LINK} activeClass={SUB_ON} inactiveClass={SUB_OFF}>
                    <Folder />
                    <span class="truncate">{p.name}</span>
                  </A>
                </li>
              )}
            </For>
          </ul>
        </Show>
      </div>
    </li>
  );
}
