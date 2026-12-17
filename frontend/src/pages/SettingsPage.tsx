import { For } from "solid-js";
import { AccountCard } from "~/components/custom/settings/AccountCard";
import { NotificationsCard } from "~/components/custom/settings/NotificationsCard";
import { SettingsCard, SettingsChoice, SettingsField } from "~/components/custom/settings/SettingsCard";
import { SettingsLayout } from "~/components/custom/settings/SettingsLayout";
import { Button } from "~/components/ui/button";
import { setColumn, setPrefs, ui, type UiConfig } from "~/config/ui";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { clearCache } from "~/lib/persist";
import { toast } from "~/stores/toast";

const COLUMNS: (keyof UiConfig["columns"])[] = ["estimate", "labels", "assignee", "project", "updated"];

const clear = () =>
  clearCache().then(
    () => toast.success(t("settings.cleared")),
    () => toast.error(t("settings.clearFailed")),
  );

/**
 * "/settings" — my account, where notifications arrive, and this browser's preferences (R15, R61, R62): issue
 * lists, realtime transport, local cache. Theme and language moved to the workspace menu in the sidebar.
 */
export default function SettingsPage() {
  usePageMeta(() => ({ title: t("routes.settings"), crumbs: [] }));
  return (
    <SettingsLayout title={t("settings.nav.account")} description={t("settings.pageDesc")}>
      <AccountCard />
      <NotificationsCard />
      <SettingsCard title={t("settings.issueLists")} description={t("settings.issueListsDesc")} body="rows">
        <SettingsChoice
          label={t("settings.density")}
          value={ui.density}
          onChange={(density) => setPrefs({ density })}
          options={[
            ["compact", t("settings.compact")],
            ["comfortable", t("settings.comfortable")],
          ]}
        />
        <SettingsChoice
          label={t("settings.layout")}
          value={ui.defaultLayout}
          onChange={(defaultLayout) => setPrefs({ defaultLayout })}
          options={[
            ["list", t("settings.list")],
            ["board", t("settings.board")],
          ]}
        />
        <SettingsField label={t("settings.columns")}>
          <fieldset class="flex flex-wrap gap-x-4 gap-y-2 sm:justify-end">
            <legend class="sr-only">{t("settings.columns")}</legend>
            <For each={COLUMNS}>
              {(c) => (
                <label class="flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    class="size-4 accent-primary"
                    checked={ui.columns[c]}
                    onChange={(e) => setColumn(c, e.currentTarget.checked)}
                  />
                  {t(`settings.col.${c}`)}
                </label>
              )}
            </For>
          </fieldset>
        </SettingsField>
      </SettingsCard>
      <SettingsCard title={t("settings.connection")} description={t("settings.connectionDesc")} body="rows">
        <SettingsChoice
          label={t("settings.realtime")}
          hint={t("settings.realtimeHint")}
          note={t("settings.realtimeFallback")}
          value={ui.realtime}
          onChange={(realtime) => setPrefs({ realtime })}
          options={[
            ["ws", t("settings.ws")],
            ["sse", t("settings.sse")],
          ]}
        />
      </SettingsCard>
      <SettingsCard title={t("settings.storage")} description={t("settings.storageDesc")} body="rows">
        <SettingsField label={t("settings.cache")} hint={t("settings.cacheHint")}>
          <Button variant="outline" size="sm" onClick={clear}>
            {t("settings.clearCache")}
          </Button>
        </SettingsField>
      </SettingsCard>
    </SettingsLayout>
  );
}
