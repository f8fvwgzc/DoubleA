import { ClipboardList } from "lucide-solid";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";

/** "/requests" (R81): placeholder until the Requests area is built. */
export default function RequestsPage() {
  usePageMeta(() => ({ title: t("routes.requests"), crumbs: [] }));
  return <EmptyState icon={<ClipboardList />} title={t("routes.requests")} hint={t("routes.comingSoon")} />;
}
