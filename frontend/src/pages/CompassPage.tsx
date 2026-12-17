import { Compass } from "lucide-solid";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";

/** "/compass" (R81): placeholder until the Compass area is built. */
export default function CompassPage() {
  usePageMeta(() => ({ title: t("routes.compass"), crumbs: [] }));
  return <EmptyState icon={<Compass />} title={t("routes.compass")} hint={t("routes.comingSoon")} />;
}
