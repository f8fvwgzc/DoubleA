import { For, Show } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check, ChevronDown, ChevronRight, Folder, Users } from "lucide-solid";
import { useIterations, useProjects, useTeams } from "~/api/queries/workspace";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { MenuLabel } from "~/components/custom/layout/sidebar/menu-parts";
import { t } from "~/i18n";
import type { Scope } from "~/lib/chat/types";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { MenuLoadFailed, pickerItem } from "./PickerParts";
import { iterName, ScopeTeamItems } from "./ScopeTeamItems";

/** The workspace's name, from the login roles (undefined until the session is loaded). */
export function useWorkspaceName(ws: () => string) {
  const s = useSession();
  return () => s.me()?.available_roles.find((r) => r.workspace_id === ws())?.workspace_name ?? undefined;
}

/** Where the chat is about: workspace › team › project › iteration, as a breadcrumb pill. */
export function ScopePicker(props: {
  ws: string;
  value: Scope;
  onChange: (s: Scope) => void;
  disabled?: boolean;
}) {
  const wsName = useWorkspaceName(() => props.ws);
  const teams = useTeams(() => props.ws);
  const projects = useProjects(() => props.ws);
  const iterations = useIterations(() => props.value.team_id);
  const team = () => (teams.isSuccess ? teams.data.find((x) => x.id === props.value.team_id) : undefined);
  const project = () =>
    projects.isSuccess ? projects.data.find((p) => p.id === props.value.project_id) : undefined;
  const iteration = () =>
    iterations.isSuccess ? iterations.data.find((c) => c.id === props.value.iteration_id) : undefined;
  const crumbs = () =>
    [
      wsName() ?? t("composer.scope.workspace"),
      team()?.key,
      project()?.name,
      iteration() && iterName(iteration()!),
    ].filter((x): x is string => !!x);
  return (
    <DropdownMenu placement="bottom-start" gutter={6}>
      <DropdownMenuTrigger
        disabled={props.disabled}
        aria-label={t("composer.scope.pick", crumbs().join(" › "))}
        class="inline-flex h-7 min-w-0 items-center gap-1 rounded-full border bg-background px-2.5 text-xs text-muted-foreground transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 data-[expanded]:bg-accent [&_svg]:size-3.5 [&_svg]:shrink-0"
      >
        <Folder />
        <For each={crumbs()}>
          {(c, i) => (
            <>
              <Show when={i() > 0}>
                <ChevronRight aria-hidden="true" class="opacity-60" />
              </Show>
              <span class={cn("max-w-32 truncate", i() === crumbs().length - 1 && "text-foreground")}>
                {c}
              </span>
            </>
          )}
        </For>
        <ChevronDown class="ml-0.5" />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-60">
        {/* Every MenuLabel (Kobalte GroupLabel) needs a DM.Group around it and its items: Kobalte throws otherwise. */}
        <DM.Group>
          <MenuLabel>{t("composer.scope.label")}</MenuLabel>
          <DropdownMenuItem onSelect={() => props.onChange({})}>
            <Folder class="text-muted-foreground" />
            <span class="flex-1 truncate">{wsName() ?? t("composer.scope.whole")}</span>
            <Show when={!props.value.team_id}>
              <Check class="opacity-60" />
            </Show>
          </DropdownMenuItem>
        </DM.Group>
        <Show when={teams.isError}>
          <DropdownMenuSeparator />
          <MenuLoadFailed
            text={t("composer.scope.teamsFailed")}
            busy={teams.isFetching}
            onRetry={() => void teams.refetch()}
          />
        </Show>
        <Show when={teams.isSuccess && teams.data.length > 0}>
          <DropdownMenuSeparator />
          <DM.Group>
            <MenuLabel>{t("composer.scope.teams")}</MenuLabel>
            <For each={teams.isSuccess ? teams.data : []}>
              {(tm) => (
                <DM.Sub overlap gutter={4} shift={-6}>
                  <DM.SubTrigger class={pickerItem}>
                    <Users class="text-muted-foreground" />
                    <span class="flex-1 truncate">{tm.name}</span>
                    <span class="text-xs text-muted-foreground">{tm.key}</span>
                    <ChevronRight class="text-muted-foreground" />
                  </DM.SubTrigger>
                  <DM.Portal>
                    <DM.SubContent class="z-50 max-h-96 w-60 overflow-y-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md">
                      <ScopeTeamItems ws={props.ws} team={tm} value={props.value} onChange={props.onChange} />
                    </DM.SubContent>
                  </DM.Portal>
                </DM.Sub>
              )}
            </For>
          </DM.Group>
        </Show>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
