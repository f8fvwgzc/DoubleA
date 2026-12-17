import { For, type JSX } from "solid-js";
import { A } from "@solidjs/router";
import { CircleUser, Network, Users } from "lucide-solid";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";

type Item = { href: string; label: () => string; icon: () => JSX.Element; show?: () => boolean };

/**
 * Settings sub-nav (left column on wide screens, a scrollable row above the content on narrow ones).
 * Only sections DoubleA has. Organization (/organization) shows to workspace admins (Cedar `settings.manage`:
 * integrations), and in agentic mode to everyone who may use agents (`agent.use`: agent setup and skills, R82).
 */
export function SettingsNav() {
  const s = useSession();
  const items: Item[] = [
    { href: "/settings", label: () => t("settings.nav.account"), icon: () => <CircleUser /> },
    { href: "/members", label: () => t("settings.nav.members"), icon: () => <Users /> },
    {
      href: "/organization",
      label: () => t("settings.nav.organization"),
      icon: () => <Network />,
      show: () => s.can("settings.manage") || (s.agentic() && s.can("agent.use")),
    },
  ];
  return (
    <nav
      aria-label={t("settings.nav.label")}
      class="min-w-0 md:sticky md:top-10 md:w-56 md:shrink-0 md:self-start"
    >
      {/* p-1 inside the narrow-screen scroll row keeps focus rings from being clipped. */}
      <ul class="-m-1 flex gap-1 overflow-x-auto p-1 md:m-0 md:flex-col md:overflow-visible md:p-0">
        <For each={items.filter((i) => i.show?.() ?? true)}>
          {(i) => (
            <li class="shrink-0">
              {/* The router sets aria-current="page" on the exact match. Text colour only in the
                  active/inactive classes: two colour utilities in one class list would clash. */}
              <A
                href={i.href}
                end
                class="flex h-8 items-center gap-2 rounded-md px-2 text-sm whitespace-nowrap transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted-foreground"
                activeClass="bg-accent font-medium text-foreground"
                inactiveClass="text-foreground/80"
              >
                {i.icon()}
                <span class="truncate">{i.label()}</span>
              </A>
            </li>
          )}
        </For>
      </ul>
    </nav>
  );
}
