import { For, Match, Show, Switch } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check, Library } from "lucide-solid";
import { useSkills, type Skill } from "~/api/queries/runs";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { MenuLabel } from "~/components/custom/layout/sidebar/menu-parts";
import { t } from "~/i18n";
import { barTrigger } from "./ApprovalToggle";
import { MenuLoadFailed, MenuNote } from "./PickerParts";

/** At most this many skills per chat: work-svc ChatIn.skills (schemas/agent_chat.py) answers 422 past it. */
export const MAX_SKILLS = 20;

/** The registry route answers plain dicts: keep only the rows that look like a skill. */
const isSkill = (x: unknown): x is Skill =>
  !!x &&
  typeof x === "object" &&
  typeof (x as Skill).key === "string" &&
  typeof (x as Skill).name === "string";

/** Skills from the registry for this chat; several at once (up to MAX_SKILLS), the menu stays open while toggling. */
export function SkillsPicker(props: {
  ws: string;
  value: string[];
  onChange: (keys: string[]) => void;
  disabled?: boolean;
}) {
  const navigate = useNavigate();
  const skills = useSkills(() => props.ws);
  const list = () => (skills.isSuccess ? (skills.data as unknown[]).filter(isSkill) : []);
  const full = () => props.value.length >= MAX_SKILLS;
  const toggle = (key: string, on: boolean) => {
    if (on && full()) return;
    props.onChange(on ? [...new Set([...props.value, key])] : props.value.filter((k) => k !== key));
  };
  return (
    <DropdownMenu placement="bottom-start" gutter={6}>
      <DropdownMenuTrigger
        disabled={props.disabled}
        aria-label={t("composer.skills.pick", props.value.length)}
        class={barTrigger}
      >
        <Library />
        <span class="tabular-nums">{t("composer.skills.label", props.value.length)}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-72">
        <DM.Group>
          <MenuLabel>{t("composer.skills.title")}</MenuLabel>
          <div class="max-h-72 overflow-y-auto">
            <Switch>
              <Match when={skills.isError}>
                <MenuLoadFailed
                  text={t("skills.loadFailed")}
                  busy={skills.isFetching}
                  onRetry={() => void skills.refetch()}
                />
              </Match>
              <Match when={skills.isPending}>
                <MenuNote>{t("common.loading")}</MenuNote>
              </Match>
              <Match when={list().length === 0}>
                <MenuNote>{t("composer.skills.none")}</MenuNote>
              </Match>
              <Match when={true}>
                <Show when={full()}>
                  <MenuNote>{t("composer.skills.max", MAX_SKILLS)}</MenuNote>
                </Show>
                <For each={list()}>
                  {(k) => (
                    <DM.CheckboxItem
                      checked={props.value.includes(k.key)}
                      // At the limit only the picked ones stay usable: they can still be unticked.
                      disabled={full() && !props.value.includes(k.key)}
                      onChange={(on) => toggle(k.key, on)}
                      closeOnSelect={false}
                      class="group relative flex cursor-default items-start gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[disabled]:opacity-50 data-[highlighted]:bg-accent"
                    >
                      <span class="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-sm border group-data-[checked]:border-primary group-data-[checked]:bg-primary group-data-[checked]:text-primary-foreground">
                        <DM.ItemIndicator class="flex">
                          <Check class="size-3" />
                        </DM.ItemIndicator>
                      </span>
                      <span class="flex min-w-0 flex-1 flex-col">
                        <DM.ItemLabel class="truncate">{k.name}</DM.ItemLabel>
                        <Show when={k.description}>
                          <DM.ItemDescription
                            class="truncate text-xs text-muted-foreground"
                            title={k.description}
                          >
                            {k.description}
                          </DM.ItemDescription>
                        </Show>
                      </span>
                    </DM.CheckboxItem>
                  )}
                </For>
              </Match>
            </Switch>
          </div>
        </DM.Group>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => navigate("/organization")} class="text-muted-foreground">
          <Library />
          {t("composer.skills.manage")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
