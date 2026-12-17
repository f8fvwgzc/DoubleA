import { For, Match, Show, Switch } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check, FolderKanban, Users } from "lucide-solid";
import { useIterations, useProjects } from "~/api/queries/workspace";
import type { Iteration, Project, Team } from "~/api/types";
import { DropdownMenuItem } from "~/components/ui/dropdown-menu";
import { MenuLabel } from "~/components/custom/layout/sidebar/menu-parts";
import { t } from "~/i18n";
import type { Scope } from "~/lib/chat/types";
import { MenuLoadFailed, MenuNote, pickerItem } from "./PickerParts";

export const iterName = (c: Iteration) => c.name || t("composer.scope.iteration", c.number);

/** Current and planned iterations, soonest first, plus the chosen one if it is older. */
const openIterations = (list: Iteration[], chosen?: string) =>
  list
    .filter((c) => c.id === chosen || c.state === "current" || c.state === "planned")
    .toSorted((a, b) => a.starts_on.localeCompare(b.starts_on))
    .slice(0, 6);

/**
 * One team's submenu: the whole team, a project, an iteration. Mounted only while open, so it loads lazily.
 * Each MenuLabel (Kobalte GroupLabel) sits in a DM.Group with the items it names: Kobalte throws otherwise.
 */
export function ScopeTeamItems(props: {
  ws: string;
  team: Team;
  value: Scope;
  onChange: (s: Scope) => void;
}) {
  const projects = useProjects(() => props.ws);
  const iterations = useIterations(() => props.team.id);
  const same = () => props.value.team_id === props.team.id;
  const live = (p: Project) =>
    p.id === props.value.project_id || !["completed", "canceled"].includes(p.status);
  const teamProjects = () =>
    projects.isSuccess ? projects.data.filter((p) => p.team_id === props.team.id && live(p)) : [];
  const list = () => (iterations.isSuccess ? openIterations(iterations.data, props.value.iteration_id) : []);
  const pick = (p: Partial<Scope>) => {
    const keep = same() ? props.value : {};
    const next: Scope = {
      team_id: props.team.id,
      project_id: keep.project_id,
      iteration_id: keep.iteration_id,
      ...p,
    };
    props.onChange(Object.fromEntries(Object.entries(next).filter(([, v]) => !!v)) as Scope);
  };
  return (
    <>
      <DropdownMenuItem onSelect={() => props.onChange({ team_id: props.team.id })}>
        <Users class="text-muted-foreground" />
        <span class="flex-1 truncate">{t("composer.scope.wholeTeam", props.team.key)}</span>
        <Show when={same() && !props.value.project_id && !props.value.iteration_id}>
          <Check class="opacity-60" />
        </Show>
      </DropdownMenuItem>
      <DM.Group>
        <MenuLabel>{t("composer.scope.projects")}</MenuLabel>
        <Switch>
          <Match when={projects.isError}>
            <MenuLoadFailed
              text={t("composer.scope.projectsFailed")}
              busy={projects.isFetching}
              onRetry={() => void projects.refetch()}
            />
          </Match>
          <Match when={projects.isPending}>
            <MenuNote>{t("common.loading")}</MenuNote>
          </Match>
          <Match when={teamProjects().length === 0}>
            <MenuNote>{t("composer.scope.noProjects")}</MenuNote>
          </Match>
          <Match when={true}>
            <For each={teamProjects()}>
              {(p) => (
                <DM.CheckboxItem
                  class={pickerItem}
                  closeOnSelect
                  checked={same() && props.value.project_id === p.id}
                  onChange={(on) => pick({ project_id: on ? p.id : undefined })}
                >
                  <FolderKanban class="text-muted-foreground" />
                  <DM.ItemLabel class="flex-1 truncate">{p.name}</DM.ItemLabel>
                  <DM.ItemIndicator class="flex">
                    <Check class="opacity-60" />
                  </DM.ItemIndicator>
                </DM.CheckboxItem>
              )}
            </For>
          </Match>
        </Switch>
      </DM.Group>
      <DM.Group>
        <MenuLabel>{t("composer.scope.iterations")}</MenuLabel>
        <Switch>
          <Match when={iterations.isError}>
            <MenuLoadFailed
              text={t("composer.scope.iterationsFailed")}
              busy={iterations.isFetching}
              onRetry={() => void iterations.refetch()}
            />
          </Match>
          <Match when={iterations.isPending}>
            <MenuNote>{t("common.loading")}</MenuNote>
          </Match>
          <Match when={list().length === 0}>
            <MenuNote>{t("composer.scope.noIterations")}</MenuNote>
          </Match>
          <Match when={true}>
            <For each={list()}>
              {(c) => (
                <DM.CheckboxItem
                  class={pickerItem}
                  closeOnSelect
                  checked={same() && props.value.iteration_id === c.id}
                  onChange={(on) => pick({ iteration_id: on ? c.id : undefined })}
                >
                  <DM.ItemLabel class="flex-1 truncate">{iterName(c)}</DM.ItemLabel>
                  <Show when={c.state === "current"}>
                    <span class="text-xs text-muted-foreground">{t("composer.scope.current")}</span>
                  </Show>
                  <DM.ItemIndicator class="flex">
                    <Check class="opacity-60" />
                  </DM.ItemIndicator>
                </DM.CheckboxItem>
              )}
            </For>
          </Match>
        </Switch>
      </DM.Group>
    </>
  );
}
