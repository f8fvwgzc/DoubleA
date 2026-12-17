import { Plus } from "lucide-solid";
import { statusLabel } from "~/api/types";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { openNewIssue, type NewIssueDefaults } from "../issue/NewIssueDialog";

/** The "+" on the Backlog column or group: every issue starts there (R85), so no other status has one. */
export function NewInBacklog(props: { defaults?: NewIssueDefaults; class?: string }) {
  return (
    <button
      type="button"
      class={cn(
        "rounded p-1 text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
        props.class,
      )}
      aria-label={t("board.newIn", statusLabel("Backlog"))}
      title={t("board.newIn", statusLabel("Backlog"))}
      onClick={() => openNewIssue(props.defaults)}
    >
      <Plus class="size-3.5" aria-hidden="true" />
    </button>
  );
}
