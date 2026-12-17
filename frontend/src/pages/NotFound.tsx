import { A } from "@solidjs/router";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";

export default function NotFound() {
  usePageMeta(() => ({ title: t("routes.notFound"), crumbs: [] }));
  return (
    <EmptyState
      title={t("routes.notFound")}
      hint={t("routes.notFoundHint")}
      action={
        <A href="/" class="text-sm text-primary underline-offset-4 hover:underline">
          {t("routes.backHome")}
        </A>
      }
    />
  );
}
