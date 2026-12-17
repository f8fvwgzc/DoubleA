import { Library } from "lucide-solid";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";

/** "/knowledge" (R81): placeholder until the Knowledge & Artifacts area is built. */
export default function KnowledgePage() {
  usePageMeta(() => ({ title: t("routes.knowledge"), crumbs: [] }));
  return <EmptyState icon={<Library />} title={t("routes.knowledge")} hint={t("routes.comingSoon")} />;
}
