/*
 * ProfileMenu – ported from affectUI "Profile Menu" (clean style).
 * Source: https://www.affectui.com/components/profile-menu
 *         https://github.com/flohoeller/affectui/blob/main/components/profile-menu-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { DropdownMenu, type DropdownMenuRootProps } from "@kobalte/core/dropdown-menu";
import { ChevronsUpDown, CircleHelp, Keyboard, LogOut, Settings } from "lucide-solid";
import { For, Show, type JSX } from "solid-js";
import { cn } from "~/lib/utils";
import { HAIRLINE, POPOVER } from "../tones";
import { Avatar } from "./Avatar";
import { Badge } from "./Badge";
import { PROFILE_ROW as ROW, SetupProgress, type ProfileSetup } from "./ProfileMenuSetup";

export type { ProfileSetup } from "./ProfileMenuSetup";

export type ProfileMenuItem = {
  id: string;
  label: string;
  icon?: JSX.Element;
  /** Small pill on the right, e.g. "New" */
  badge?: string;
  onSelect?: () => void;
};

export type ProfileMenuProps = {
  name: string;
  email: string;
  /** Picture URL – the initials show while it loads and when it fails */
  avatar?: string;
  /** The actions – Settings, Keyboard shortcuts, Help & docs and Log out when left out */
  items?: ProfileMenuItem[];
  /** Profile setup progress under the actions – leave empty to hide */
  setup?: ProfileSetup;
  /** Where the card opens, next to the account button */
  placement?: DropdownMenuRootProps["placement"];
  /** Classes for the account button */
  class?: string;
};

const defaultItems = (): ProfileMenuItem[] => [
  { id: "settings", label: "Settings", icon: <Settings /> },
  { id: "shortcuts", label: "Keyboard shortcuts", icon: <Keyboard /> },
  { id: "help", label: "Help & docs", icon: <CircleHelp />, badge: "New" },
  { id: "logout", label: "Log out", icon: <LogOut /> },
];

const ICON =
  "grid size-4 shrink-0 place-items-center text-black/45 transition-colors duration-[140ms] dark:text-white/46 [&_svg]:size-4 [&_svg]:stroke-[1.25] group-data-[highlighted]/row:text-black/88 dark:group-data-[highlighted]/row:text-white/90";

/** The account button and its card: the signed-in user, menu actions and profile setup progress */
export function ProfileMenu(props: ProfileMenuProps) {
  // Gaps in the list are skipped
  const list = () =>
    (Array.isArray(props.items) ? props.items : props.items === undefined ? defaultItems() : []).filter(
      (item): item is ProfileMenuItem => !!item && typeof item === "object",
    );
  const shownName = () => (typeof props.name === "string" ? props.name.trim() : "");
  const who = () => shownName() || props.email;
  return (
    <DropdownMenu placement={props.placement ?? "bottom-start"} gutter={6}>
      <DropdownMenu.Trigger
        class={cn(
          "flex h-8 max-w-full min-w-0 cursor-pointer items-center gap-2 rounded-[6px] border-0 bg-transparent px-1.5 text-[13px] font-medium",
          "text-black/88 transition-colors duration-[120ms] hover:bg-black/4 aria-expanded:bg-black/4 dark:text-white/90",
          "dark:hover:bg-white/6 dark:aria-expanded:bg-white/6",
          "outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0060e2b3]",
          props.class,
        )}
      >
        <Avatar name={who()} src={props.avatar} size={24} />
        <span class="min-w-0 truncate">{who()}</span>
        <ChevronsUpDown class="size-3.5 shrink-0 text-black/45 dark:text-white/45" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          aria-label="Account"
          class={cn(
            POPOVER,
            "z-50 w-[260px] max-w-[calc(100vw-16px)] p-1 text-[13px] leading-5 antialiased outline-none",
            "origin-(--kb-menu-content-transform-origin) animate-in duration-200 fade-in-0 zoom-in-95 motion-reduce:animate-none",
          )}
        >
          {/* The signed-in user, separated from the actions by a hairline */}
          <header
            class={cn("-mx-1 mb-1 flex items-center gap-2.5 border-b-[0.5px] px-3 pt-2 pb-2.5", HAIRLINE)}
          >
            <Avatar name={who()} src={props.avatar} size={32} />
            <span class="grid min-w-0">
              <Show when={shownName()}>
                <span dir="auto" title={shownName()} class="truncate font-medium text-black dark:text-white">
                  {shownName()}
                </span>
              </Show>
              <span
                dir="auto"
                title={props.email}
                class="truncate text-xs leading-4 text-black/45 dark:text-white/46"
              >
                {props.email}
              </span>
            </span>
          </header>
          {/* A long list scrolls; long labels shorten instead of widening the card */}
          <div class="grid max-h-80 grid-cols-[minmax(0,1fr)] overflow-y-auto overscroll-contain">
            <For each={list()}>
              {(item) => (
                <DropdownMenu.Item
                  onSelect={() => item.onSelect?.()}
                  class={cn(ROW, "h-8 gap-2.5 pointer-coarse:h-10")}
                >
                  <span aria-hidden="true" class={ICON}>
                    {item.icon}
                  </span>
                  <span dir="auto" title={item.label} class="min-w-0 flex-1 truncate">
                    {item.label}
                  </span>
                  <Show when={item.badge}>
                    <Badge tone="danger" class="max-w-1/2" title={item.badge}>
                      {item.badge}
                    </Badge>
                  </Show>
                </DropdownMenu.Item>
              )}
            </For>
          </div>
          <Show when={props.setup}>{(setup) => <SetupProgress {...setup()} />}</Show>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu>
  );
}
