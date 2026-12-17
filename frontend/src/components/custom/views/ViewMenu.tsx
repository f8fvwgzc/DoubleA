import { useNavigate } from "@solidjs/router";
import { Ellipsis, Pencil, Trash2, UserRound, Users } from "lucide-solid";
import { useDeleteView, useUpdateView, viewIn } from "~/api/mutations/views";
import type { ViewOut } from "~/api/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";

/**
 * The active view's "…" menu, for its owner or a workspace admin: edit (name, description, sharing),
 * share with the workspace or make personal, delete. Deleting the open view goes back to `base`.
 */
export function ViewMenu(props: { view: ViewOut; active: boolean; base: string; onEdit: () => void }) {
  const navigate = useNavigate();
  const update = useUpdateView();
  const remove = useDeleteView();

  const toggleShare = () => {
    const shared = !props.view.shared;
    // mutateAsync, not mutate's onSuccess: that one is skipped once this menu unmounts (the view tab
    // re-renders, or the view goes), and the toast must still show. A failure already toasted in the hook.
    update
      .mutateAsync({ id: props.view.id, body: viewIn(props.view, { shared }) })
      .then(() => toast.success(shared ? t("views.nowShared") : t("views.nowPersonal")))
      .catch(() => undefined);
  };
  const del = async () => {
    const v = props.view;
    const ok = await confirm({
      title: t("views.confirmDelete.title", v.name),
      description: v.shared ? t("views.confirmDelete.shared") : t("views.confirmDelete.personal"),
      confirmLabel: t("views.confirmDelete.confirm"),
      destructive: true,
    });
    if (!ok) return;
    if (props.active) navigate(props.base);
    remove
      .mutateAsync(v.id)
      .then(() => toast.success(t("views.deleted", v.name)))
      .catch(() => undefined);
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={t("views.menu", props.view.name)}
        title={t("views.menu", props.view.name)}
        class="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 data-[expanded]:bg-accent"
      >
        <Ellipsis class="size-3.5" />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-52">
        <DropdownMenuItem onSelect={() => props.onEdit()}>
          <Pencil class="text-muted-foreground" />
          {t("views.edit")}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={toggleShare}>
          {props.view.shared ? (
            <UserRound class="text-muted-foreground" />
          ) : (
            <Users class="text-muted-foreground" />
          )}
          {props.view.shared ? t("views.unshare") : t("views.share")}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem class="text-destructive data-[highlighted]:text-destructive" onSelect={del}>
          <Trash2 />
          {t("views.delete")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
