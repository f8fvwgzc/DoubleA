import { createSignal, For, Show } from "solid-js";
import { Plus } from "lucide-solid";
import { ApiError } from "~/api/client";
import { failed } from "~/api/mutations/feedback";
import { useTeamMemberWrites } from "~/api/mutations/teamMembers";
import { useMembers, useTeamMembers } from "~/api/queries/workspace";
import type { TeamMemberOut, TeamRole } from "~/api/gen/types.gen";
import type { Team } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { canManageTeam } from "~/lib/iterations";
import { useSession } from "~/lib/session";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { TeamMemberRow } from "./TeamMemberRow";

const PICK = "pick"; // Kobalte treats "" as no selection
const oops = (e: unknown) =>
  e instanceof ApiError && e.status === 409
    ? toast.error(t("iterations.members.needsOwner"))
    : failed(t("iterations.members.failed"), e);

/**
 * Members (R83): the team's people and agents, owners first. Owners and workspace admins add workspace
 * members, switch Owner/Member and remove (which also drops the team's projects). The server keeps the last owner.
 */
export function MembersSection(props: { team: Team }) {
  const s = useSession();
  const members = useTeamMembers(() => props.team.id);
  const everyone = useMembers(s.wsId);
  const w = useTeamMemberWrites(() => props.team.id);
  const [pick, setPick] = createSignal(PICK);
  const allowed = () => canManageTeam(s, props.team);
  const inTeam = () => new Set((members.data ?? []).map((m) => m.user.id));
  const candidates = () =>
    (everyone.data ?? [])
      .filter((m) => !inTeam().has(m.user.id))
      .toSorted((a, b) => a.user.name.localeCompare(b.user.name))
      .map((m) => ({ value: m.user.id, label: `${m.user.name} · ${m.user.email}` }));

  const add = async (e: Event) => {
    e.preventDefault();
    const id = pick();
    if (id === PICK || w.put.isPending) return;
    try {
      const m = await w.put.mutateAsync({ user_id: id, role: "member" });
      setPick(PICK);
      toast.success(t("iterations.members.added", m.user.name));
    } catch (err) {
      oops(err);
    }
  };
  const setRole = (m: TeamMemberOut, role: TeamRole) =>
    w.put.mutateAsync({ user_id: m.user.id, role }).catch(oops);
  const remove = async (m: TeamMemberOut) => {
    const yes = await confirm({
      title: t("iterations.members.remove", m.user.name),
      description: t("iterations.members.confirmRemove", m.user.name),
      confirmLabel: t("iterations.members.remove", m.user.name),
      destructive: true,
    });
    if (!yes) return;
    w.remove
      .mutateAsync(m.user.id)
      .then(() => toast.success(t("iterations.members.removed", m.user.name)), oops);
  };

  return (
    <div class="flex flex-col gap-4">
      <p class="text-sm text-muted-foreground">{t("iterations.members.intro")}</p>
      <Show when={allowed()}>
        <form class="flex items-center gap-2" onSubmit={add}>
          <Show
            when={candidates().length || everyone.isPending}
            fallback={<p class="text-sm text-muted-foreground">{t("iterations.members.nobody")}</p>}
          >
            <Select
              class="max-w-sm"
              aria-label={t("iterations.members.pick")}
              placeholder={t("iterations.members.pick")}
              options={candidates()}
              value={pick() === PICK ? null : pick()}
              onChange={setPick}
            />
            <Button type="submit" variant="outline" disabled={pick() === PICK || w.put.isPending}>
              <Plus aria-hidden="true" />
              {w.put.isPending ? t("iterations.members.adding") : t("iterations.members.add")}
            </Button>
          </Show>
        </form>
      </Show>
      <Show when={!members.isPending} fallback={<Skeleton class="h-32" />}>
        <ul class="rounded-md border px-2" aria-busy={w.put.isPending || w.remove.isPending}>
          <For each={members.data}>
            {(m) => (
              <TeamMemberRow
                member={m}
                me={m.user.id === s.me()?.user.id}
                editable={allowed()}
                onRole={(r) => void setRole(m, r)}
                onRemove={() => void remove(m)}
              />
            )}
          </For>
        </ul>
      </Show>
    </div>
  );
}
