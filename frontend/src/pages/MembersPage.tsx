import { createSignal, Show } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { ok } from "~/api/client";
import * as sdk from "~/api/gen/sdk.gen";
import { zMemberIn } from "~/api/gen/zod.gen";
import { keys } from "~/api/keys";
import { useMembers } from "~/api/queries/workspace";
import { FieldError } from "~/components/custom/common/FieldError";
import { FormSelect } from "~/components/custom/common/FormSelect";
import { createFieldErrors, INVALID } from "~/components/custom/org/fieldErrors";
import { MemberList, memberRoleLabel } from "~/components/custom/settings/MemberList";
import { SettingsCard } from "~/components/custom/settings/SettingsCard";
import { SettingsLayout } from "~/components/custom/settings/SettingsLayout";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";

type InviteRole = "member" | "guest" | "workspace_admin";
const INVITE_ROLES: InviteRole[] = ["member", "guest", "workspace_admin"];

/** "/members" — people and agents (R23; agents only when agentic). Invite card when Cedar allows member.manage. */
export default function MembersPage() {
  const s = useSession();
  const list = useMembers(s.wsId); // same cache entry as the lookup; adds loading and error states
  // NON_AGENTIC: agent accounts are agentic data, so they are left out of the list and the count.
  const members = () => (list.data ?? []).filter((m) => s.agentic() || m.user.kind !== "agent");
  const qc = useQueryClient();
  const e = createFieldErrors("invite", ["email", "role"]);
  const [email, setEmail] = createSignal("");
  const [role, setRole] = createSignal<InviteRole>("member");
  const [busy, setBusy] = createSignal(false);
  let emailEl: HTMLInputElement | undefined;
  let roleEl: HTMLButtonElement | undefined;
  // Focus the first invalid field, so its message is read out (a click leaves focus on the button).
  const focusInvalid = () => (e.of("email") ? emailEl : e.of("role") ? roleEl : undefined)?.focus();
  usePageMeta(() => ({
    title: t("routes.members"),
    crumbs: [{ label: t("routes.settings"), href: "/settings" }],
  }));

  const invite = async (ev: SubmitEvent) => {
    ev.preventDefault();
    const r = check(zMemberIn.extend({ email: z.email() }), { email: email().trim(), role: role() });
    if (!r.ok) {
      e.show(r.errors);
      return focusInvalid();
    }
    setBusy(true);
    try {
      await ok(sdk.inviteMember({ path: { ws_id: s.wsId()! }, body: r.data }));
      toast.success(t("members.invited", r.data.email));
      setEmail("");
      e.reset();
      qc.invalidateQueries({ queryKey: keys.members(s.wsId()!) });
    } catch (err) {
      e.fail(err);
      focusInvalid();
    } finally {
      setBusy(false);
    }
  };

  return (
    <SettingsLayout title={t("routes.members")} description={t("members.pageDesc")}>
      <Show when={s.can("member.manage")}>
        <SettingsCard title={t("members.inviteTitle")} description={t("members.inviteDesc")}>
          <form onSubmit={invite} novalidate class="flex flex-col gap-1">
            <div class="flex flex-col gap-2 sm:flex-row sm:items-start">
              <div class="flex min-w-0 flex-1 flex-col gap-1">
                <Input
                  ref={(el) => (emailEl = el)}
                  type="email"
                  class={INVALID}
                  placeholder={t("members.emailPlaceholder")}
                  aria-label={t("members.email")}
                  aria-invalid={!!e.of("email")}
                  aria-describedby={e.id("email")}
                  value={email()}
                  onInput={(ev) => {
                    setEmail(ev.currentTarget.value);
                    e.clear("email");
                  }}
                />
                <FieldError id={e.msgId("email")} message={e.of("email")} />
              </div>
              <FormSelect
                ref={(el) => (roleEl = el)}
                aria-label={t("members.role")}
                aria-invalid={!!e.of("role")}
                aria-describedby={e.id("role")}
                class="w-full sm:w-44"
                value={role()}
                onChange={(v) => {
                  setRole(v);
                  e.clear("role");
                }}
                options={INVITE_ROLES.map((r) => ({ value: r, label: memberRoleLabel(r) }))}
              />
              <Button type="submit" disabled={busy()}>
                {t("members.invite")}
              </Button>
            </div>
            <FieldError id={e.msgId("role")} message={e.of("role")} />
            <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
          </form>
        </SettingsCard>
      </Show>
      <SettingsCard
        title={t("members.listTitle")}
        description={list.data ? t("members.count", members().length) : undefined}
        body="flush"
      >
        <MemberList members={members()} pending={list.isPending} failed={list.isError} />
      </SettingsCard>
    </SettingsLayout>
  );
}
