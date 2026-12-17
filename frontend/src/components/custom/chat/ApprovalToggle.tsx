import { For, Show } from "solid-js";
import { Dynamic } from "solid-js/web";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Check, Hand, ShieldCheck } from "lucide-solid";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import type { Approval } from "~/lib/chat/types";
import { cn } from "~/lib/utils";

/** `short`: the visible label in the side panel's bar ("ask", the usual mode, shows only its icon there). */
const MODES = [
  {
    value: "ask",
    icon: Hand,
    label: () => t("composer.approval.ask"),
    short: () => "",
    desc: () => t("composer.approval.askDesc"),
  },
  {
    value: "auto",
    icon: ShieldCheck,
    label: () => t("composer.approval.auto"),
    short: () => t("composer.approval.autoShort"),
    desc: () => t("composer.approval.autoDesc"),
  },
] as const;

/** "Approve on my behalf" is the riskier mode: amber, so it is not missed once picked. */
const AUTO =
  "text-amber-700 hover:text-amber-800 data-[expanded]:text-amber-800 dark:text-amber-400 dark:hover:text-amber-300 dark:data-[expanded]:text-amber-300";

/** Shared look of the small pickers in the composer bar. */
export const barTrigger =
  "inline-flex h-7 min-w-0 shrink-0 items-center gap-1.5 rounded-md px-2 text-xs text-muted-foreground transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 data-[expanded]:bg-accent data-[expanded]:text-foreground [&_svg]:size-3.5 [&_svg]:shrink-0";

/**
 * "Ask before actions": the run pauses on each action until the person says OK. "Approve on my behalf": it
 * approves its own actions, but never past what Cedar allows the agent. That mode stays in the draft for
 * new chats, so the trigger shows it in amber with a visible label, in the side panel too.
 */
export function ApprovalToggle(props: {
  value: Approval;
  onChange: (a: Approval) => void;
  /** Icon only (the side panel). */
  compact?: boolean;
  disabled?: boolean;
}) {
  const mode = () => MODES.find((m) => m.value === props.value) ?? MODES[0];
  const auto = () => mode().value === "auto";
  const text = () => (props.compact ? mode().short() : mode().label());
  return (
    <DropdownMenu placement="top-start" gutter={6}>
      <DropdownMenuTrigger
        disabled={props.disabled}
        aria-label={t("composer.approval.pick", mode().label())}
        title={props.compact ? mode().label() : undefined}
        class={cn(barTrigger, auto() && AUTO, !text() && "w-7 justify-center px-0")}
      >
        <Dynamic component={mode().icon} />
        <Show when={text()}>
          <span class="truncate">{text()}</span>
        </Show>
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-72">
        <DM.RadioGroup value={props.value} onChange={(v) => props.onChange(v as Approval)}>
          <DM.GroupLabel class="block px-2 pt-1.5 pb-1 text-xs font-medium text-muted-foreground">
            {t("composer.approval.label")}
          </DM.GroupLabel>
          <For each={MODES}>
            {(m) => (
              <DM.RadioItem
                value={m.value}
                closeOnSelect
                class="relative flex cursor-default items-start gap-2 rounded-sm px-2 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-accent"
              >
                <Dynamic
                  component={m.icon}
                  class={cn(
                    "mt-0.5 size-4 shrink-0 text-muted-foreground",
                    m.value === "auto" && "text-amber-600 dark:text-amber-500",
                  )}
                />
                <span class="flex min-w-0 flex-1 flex-col">
                  <DM.ItemLabel>{m.label()}</DM.ItemLabel>
                  <DM.ItemDescription class="text-xs text-muted-foreground">{m.desc()}</DM.ItemDescription>
                </span>
                <DM.ItemIndicator class="mt-0.5 flex">
                  <Check class="size-4" />
                </DM.ItemIndicator>
              </DM.RadioItem>
            )}
          </For>
        </DM.RadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
