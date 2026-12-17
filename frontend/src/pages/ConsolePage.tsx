import { createSignal } from "solid-js";
import { ShieldCheck } from "lucide-solid";
import { PrefsToggles } from "~/components/custom/chrome/PrefsToggles";
import { Breadcrumbs } from "~/components/custom/common/Breadcrumbs";
import { UsersPanel } from "~/components/custom/console/UsersPanel";
import { WorkspacesPanel } from "~/components/custom/console/WorkspacesPanel";
import { UserMenu } from "~/components/custom/layout/UserMenu";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "~/components/ui/tabs";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";

/** platform_admin login: the platform console only (workspaces, users). No workspace content. */
export default function ConsolePage() {
  const [tab, setTab] = createSignal("workspaces");
  usePageMeta(() => ({
    title: tab() === "users" ? t("console.users") : t("console.workspaces"),
    crumbs: [{ label: t("routes.console") }],
  }));
  return (
    <div class="flex min-h-dvh flex-col">
      <header class="flex h-12 items-center gap-3 border-b px-4">
        <ShieldCheck class="size-4 text-amber-500" />
        <Breadcrumbs />
        <div class="ml-auto flex items-center gap-2">
          <PrefsToggles />
          <UserMenu />
        </div>
      </header>
      <main class="mx-auto w-full max-w-5xl p-6">
        <Tabs value={tab()} onChange={setTab}>
          <TabsList>
            <TabsTrigger value="workspaces">{t("console.workspaces")}</TabsTrigger>
            <TabsTrigger value="users">{t("console.users")}</TabsTrigger>
          </TabsList>
          <TabsContent value="workspaces" class="pt-4">
            <WorkspacesPanel />
          </TabsContent>
          <TabsContent value="users" class="pt-4">
            <UsersPanel />
          </TabsContent>
        </Tabs>
      </main>
    </div>
  );
}
