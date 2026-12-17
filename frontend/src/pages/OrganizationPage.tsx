import { Show } from "solid-js";
import { useOrgSettings } from "~/api/queries/org";
import { Agentic } from "~/components/custom/common/Agentic";
import { AgentsSection } from "~/components/custom/org/AgentsSection";
import { GitHubAppCard } from "~/components/custom/org/GitHubAppCard";
import { OpenAIKeyCard } from "~/components/custom/org/OpenAIKeyCard";
import { RepositoriesCard } from "~/components/custom/org/RepositoriesCard";
import { SkillsCard } from "~/components/custom/org/SkillsCard";
import { SettingsLayout } from "~/components/custom/settings/SettingsLayout";
import { Card } from "~/components/ui/card";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";

/**
 * "/organization" — Settings → Organization (R82, R31). Agent setup first (ask an agent, proposals,
 * agents, recent runs) and the skill registry, both agentic only and for people who may use agents; then the
 * integrations (OpenAI key, agentic only; GitHub App; repositories), for workspace admins (Cedar
 * `settings.manage`) only: everyone else gets a note that admins manage them. The cards live in
 * components/custom/org.
 */
export default function OrganizationPage() {
  usePageMeta(() => ({
    title: t("routes.organization"),
    crumbs: [{ label: t("routes.settings"), href: "/settings" }],
  }));
  const s = useSession();
  const admin = () => s.can("settings.manage");
  const settings = useOrgSettings(s.wsId, admin);
  // `data` only after success: a pending read would suspend the whole page (RouteBoundary's skeleton).
  const data = () => (settings.isSuccess ? settings.data : undefined);
  return (
    <SettingsLayout
      title={t("settings.nav.organization")}
      description={s.agentic() ? t("agents.org.pageDesc") : t("org.subtitle")}
    >
      <AgentsSection />
      <SkillsCard />
      <Show
        when={admin()}
        fallback={
          <Card class="px-6 py-5 text-sm text-muted-foreground">{t("settings.integrationsAdminOnly")}</Card>
        }
      >
        <Agentic>
          <OpenAIKeyCard settings={data()} />
        </Agentic>
        <GitHubAppCard settings={data()} />
        <RepositoriesCard />
      </Show>
    </SettingsLayout>
  );
}
