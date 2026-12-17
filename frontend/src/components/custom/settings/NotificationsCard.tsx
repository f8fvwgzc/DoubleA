import { A } from "@solidjs/router";
import { buttonVariants } from "~/components/ui/button";
import { t } from "~/i18n";
import { SettingsCard, SettingsField } from "./SettingsCard";

/** Where notifications reach you (Inbox + toast). There are no per-user notification switches yet. */
export function NotificationsCard() {
  return (
    <SettingsCard
      title={t("settings.notifications")}
      description={t("settings.notificationsDesc")}
      body="rows"
    >
      <SettingsField label={t("settings.inbox")} hint={t("settings.inboxHint")}>
        <A href="/inbox" class={buttonVariants({ variant: "outline", size: "sm" })}>
          {t("settings.openInbox")}
        </A>
      </SettingsField>
    </SettingsCard>
  );
}
