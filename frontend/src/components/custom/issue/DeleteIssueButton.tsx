import { useNavigate } from "@solidjs/router";
import { Trash2 } from "lucide-solid";
import { useDeleteIssue } from "~/api/mutations/issues";
import type { Issue } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";

/** Asks first, then deletes optimistically (rolls back with an error toast if Cedar says no). */
export function DeleteIssueButton(props: { issue: Issue; teamKey?: string }) {
  const del = useDeleteIssue();
  const navigate = useNavigate();
  const run = async () => {
    const { id, identifier } = props.issue;
    const back = props.teamKey ? `/team/${props.teamKey}` : "/";
    const ok = await confirm({
      title: t("issues.page.deleteTitle", identifier),
      description: t("issues.page.deleteBody"),
      confirmLabel: t("issues.page.deleteConfirm"),
      destructive: true,
    });
    if (!ok) return;
    // mutateAsync settles even after this page unmounts; the hook itself toasts errors and rolls back.
    del.mutateAsync(id).then(
      () => toast.success(t("issues.page.deleted", identifier)),
      () => undefined,
    );
    navigate(back);
  };
  return (
    <Button
      variant="ghost"
      size="sm"
      class="mt-4 self-start text-muted-foreground hover:text-destructive"
      disabled={props.issue.id.startsWith("temp-")}
      onClick={run}
    >
      <Trash2 class="size-3.5" />
      {t("issues.page.delete")}
    </Button>
  );
}
