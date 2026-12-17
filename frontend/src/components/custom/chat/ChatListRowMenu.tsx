import { Show } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { Ellipsis, Pencil, Pin, PinOff, Trash2 } from "lucide-solid";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { pendingChat, setPendingChat } from "~/lib/chat/open";
import { AGENT_PATH } from "~/lib/chat/paths";
import { stop } from "~/lib/chat/send";
import { chatStore } from "~/lib/chat/store";
import type { Chat } from "~/lib/chat/types";
import { confirm } from "~/stores/dialog";

/** After a delete: the row below (else above) in the list, or the New chat button when none is left. */
function focusAfterDelete(nav: Element | null | undefined, nextId: string | undefined) {
  const sel = nextId && `[data-chat="${CSS.escape(nextId)}"] [data-chat-open]`;
  const row = sel ? nav?.querySelector<HTMLElement>(sel) : null;
  (row ?? nav?.querySelector<HTMLElement>("[data-new-chat]"))?.focus();
}

/**
 * The "…" menu of a chat row (R82): pin or unpin, rename, delete. Shows on hover and focus. A chat not saved
 * yet has only Delete, and not even that while its first reply starts: the server would still create it, and
 * the chat would come back. Pin and rename would only be undone when it is saved.
 */
export function ChatListRowMenu(props: {
  chat: Chat;
  title: string;
  /** The page shows this chat. */
  open: boolean;
  onRename: () => void;
}) {
  const navigate = useNavigate();
  let trigger: HTMLElement | undefined;
  const label = () => t("chat.row.menu", props.title);
  const saved = () => !!props.chat.serverId;
  const remove = async () => {
    const id = props.chat.id;
    const nav = trigger?.closest("nav");
    const ok = await confirm({
      title: t("chat.row.deleteTitle"),
      description: t("chat.row.deleteBody", props.title),
      confirmLabel: t("chat.row.delete"),
      destructive: true,
    });
    const now = chatStore.get(id);
    if (!ok || (now && !now.serverId && now.busy)) return; // its first reply started meanwhile (see above)
    const rows = [...(nav?.querySelectorAll<HTMLElement>("[data-chat]") ?? [])];
    const at = rows.findIndex((r) => r.dataset.chat === id);
    const nextId = (rows[at + 1] ?? rows[at - 1])?.dataset.chat;
    stop(id);
    // Leave the chat first: removed while the route still names it, the pane would flash "not here anymore".
    if (props.open && props.chat.number > 0) navigate(AGENT_PATH);
    if (pendingChat() === id) setPendingChat(undefined);
    queueMicrotask(() => chatStore.remove(id));
    // After the confirm dialog hands focus back (to this row's menu, which is gone by then).
    setTimeout(() => focusAfterDelete(nav, nextId));
  };
  return (
    <Show when={saved() || !props.chat.busy}>
      <DropdownMenu gutter={4} placement="bottom-end">
        <DropdownMenuTrigger
          ref={(el) => (trigger = el)}
          aria-label={label()}
          title={label()}
          class="absolute top-1.5 right-1 inline-flex size-6 items-center justify-center rounded text-muted-foreground opacity-0 outline-none group-focus-within:opacity-100 group-hover:opacity-100 hover:bg-background/80 hover:text-foreground focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring/50 data-[expanded]:bg-background/80 data-[expanded]:opacity-100 [&_svg]:size-4 [@media(hover:none)]:opacity-100"
        >
          <Ellipsis aria-hidden="true" />
        </DropdownMenuTrigger>
        <DropdownMenuContent class="w-44">
          <Show when={saved()}>
            <DropdownMenuItem onSelect={() => chatStore.setPinned(props.chat.id, !props.chat.pinned)}>
              <Show when={props.chat.pinned} fallback={<Pin class="text-muted-foreground" />}>
                <PinOff class="text-muted-foreground" />
              </Show>
              {props.chat.pinned ? t("chat.row.unpin") : t("chat.row.pin")}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => props.onRename()}>
              <Pencil class="text-muted-foreground" />
              {t("chat.row.rename")}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
          </Show>
          <DropdownMenuItem onSelect={() => void remove()} class="text-destructive">
            <Trash2 />
            {t("chat.row.delete")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </Show>
  );
}
