import { Show } from "solid-js";
import { Bot, Trash2 } from "lucide-solid";
import type { TeamMemberOut, TeamRole } from "~/api/gen/types.gen";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { Avatar } from "../../common/Avatar";

const ROLES: TeamRole[] = ["owner", "member"];
const role = (r: TeamRole) => t(`iterations.members.${r}`);

/** One team member: avatar, name (you / agent), email, role (a select for managers), remove. */
export function TeamMemberRow(props: {
  member: TeamMemberOut;
  me: boolean;
  editable: boolean;
  onRole: (role: TeamRole) => void;
  onRemove: () => void;
}) {
  const u = () => props.member.user;
  return (
    <li class="flex min-h-12 items-center gap-3 border-b px-1 py-1.5 last:border-b-0">
      <Avatar name={u().name} size="md" />
      <div class="flex min-w-0 flex-1 flex-col">
        <span class="flex min-w-0 items-center gap-1.5 text-sm">
          <span class="truncate">{u().name}</span>
          <Show when={props.me}>
            <span class="shrink-0 text-xs text-muted-foreground">({t("iterations.members.you")})</span>
          </Show>
          <Show when={u().kind === "agent"}>
            <span class="inline-flex shrink-0 items-center gap-1 rounded-full border px-1.5 text-[10px] text-muted-foreground">
              <Bot class="size-3" aria-hidden="true" />
              {t("iterations.members.agent")}
            </span>
          </Show>
        </span>
        <span class="truncate text-xs text-muted-foreground">{u().email}</span>
      </div>
      <Show
        when={props.editable}
        fallback={<span class="text-sm text-muted-foreground">{role(props.member.role)}</span>}
      >
        <Select
          class="h-8 w-28"
          aria-label={t("iterations.members.role", u().name)}
          options={ROLES.map((r) => ({ value: r, label: role(r) }))}
          value={props.member.role}
          onChange={(r) => r !== props.member.role && props.onRole(r)}
        />
        <button
          type="button"
          class="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground outline-none hover:bg-accent hover:text-destructive focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4"
          aria-label={t("iterations.members.remove", u().name)}
          title={t("iterations.members.remove", u().name)}
          onClick={() => props.onRemove()}
        >
          <Trash2 />
        </button>
      </Show>
    </li>
  );
}
