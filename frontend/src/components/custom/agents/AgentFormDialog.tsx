import { createEffect, createSignal, on, Show } from "solid-js";
import { createStore } from "solid-js/store";
import type { Enhanced } from "~/api/mutations/agents";
import { useSaveAgent } from "~/api/mutations/runs";
import { useAgents, useSkills } from "~/api/queries/runs";
import { useTeams } from "~/api/queries/workspace";
import * as D from "~/components/ui/dialog";
import { Input, Textarea } from "~/components/ui/input";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import type { FieldErrors } from "~/lib/form";
import { useSession } from "~/lib/session";
import { blank, HARNESS, KEY_RE, profileFields, teamChoices } from "./agentDraft";
import type { AgentDraft } from "./agentDraft";
import { CheckField, CheckList, Field, FormError, FormFooter, NoTeams, slug } from "./AgentFormParts";
import { AgentModelFields } from "./AgentModelFields";
import { AgentProfileFields } from "./AgentProfileFields";
import { agentBody, saveErrors } from "./agentSave";
import { ImproveWithAI } from "./ImproveWithAI";

/**
 * Create or edit an agent (R46, R90): `PUT /api/v1/agentic/agents`. Agent managers may use any team; team
 * owners only their own teams (and only agents they created); an agent with no team needs an agent
 * manager. Cedar decides on the server, and its 403 shows at the bottom of the form. Saving also makes or
 * updates the agent in OpenClaw Enterprise; a new agent fails with the server's 503 text while OCE is down.
 */
export function AgentFormDialog(props: { draft: AgentDraft | undefined; onClose: () => void }) {
  const s = useSession();
  const teams = useTeams(s.wsId);
  const skills = useSkills(s.wsId);
  const agents = useAgents(s.wsId);
  const save = useSaveAgent();
  const [v, setV] = createStore(blank());
  const [errors, setErrors] = createSignal<FieldErrors>({});
  const [keyTouched, setKeyTouched] = createSignal(false);
  const [profileOpen, setProfileOpen] = createSignal(false);
  const editing = () => !!props.draft?.key;
  const admin = () => s.can("agent.manage");
  const owns = (id: string) => s.teamRole(id) === "owner";
  const formError = () => errors()["_form"];
  createEffect(
    on(
      () => props.draft,
      (d) => (setV(blank(d)), setErrors({}), setKeyTouched(!!d?.key), setProfileOpen(!!d?.profile)),
    ),
  );
  // `data` is read only after success: a pending read would wake the page's Suspense fallback.
  const teamList = () => (teams.isSuccess ? teams.data : []);
  const teamOptions = () => teamChoices(teamList(), admin(), owns, props.draft?.team_ids ?? []);
  // "Improve with AI" costs tokens: agent managers and team owners only (the server checks too).
  const canEnhance = () => admin() || teamList().some((team) => owns(team.id));
  const suggest = (e: Enhanced) => {
    if (e.name && !v.name.trim()) onName(e.name);
    if (e.key && !editing() && !keyTouched() && !KEY_RE.test(v.key)) setV("key", e.key);
    if (e.description) setV("description", e.description);
    setV(profileFields(e.profile)); // its examples replace the stored ones
    const known = new Set((skills.isSuccess ? skills.data : []).map((k) => k.key));
    setV("skills", [...new Set([...v.skills, ...(e.skills ?? []).filter((k) => known.has(k))])]);
    if (HARNESS.some((h) => h.value === e.harness)) setV("harness_key", e.harness!);
    setProfileOpen(true);
  };
  const submit = (e: Event) => {
    e.preventDefault();
    // A team owner sends only the teams they manage; the server keeps the agent's other teams as they are.
    const teamIds = admin() ? v.team_ids : v.team_ids.filter(owns);
    const create = !editing();
    const r = agentBody(v, teamIds, admin(), create);
    if (!r.ok) return setErrors(r.errors);
    // A new agent must not take over one that exists: caught here when listed, else the server's 409 (create).
    const taken = agents.isSuccess && agents.data.some((a) => a.user.agent_key === r.data.key);
    if (create && taken) return setErrors({ key: t("agentForm.errors.keyTaken") });
    if (!admin() && !teamIds.length) return setErrors({ team_ids: t("agentForm.errors.noTeam") });
    save.mutate(r.data, { onSuccess: props.onClose, onError: (err) => setErrors(saveErrors(err, create)) });
  };
  const onName = (name: string) => {
    setV("name", name);
    if (!keyTouched()) setV("key", slug(name));
  };
  // Closing mid-save would drop the save's error: wait for the answer.
  const close = () => !save.isPending && props.onClose();
  return (
    <D.Dialog open={!!props.draft} onOpenChange={(o) => !o && close()}>
      <D.DialogContent class="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        <D.DialogHeader>
          <D.DialogTitle>
            {editing()
              ? t("agentForm.dialog.editTitle", props.draft?.name ?? "")
              : t("agentForm.dialog.newTitle")}
          </D.DialogTitle>
          <D.DialogDescription>{t("agentForm.dialog.desc")}</D.DialogDescription>
        </D.DialogHeader>
        <form id="agent-form" onSubmit={submit} class="flex flex-col gap-4">
          <div class="grid gap-4 sm:grid-cols-2">
            <Field label={t("agentForm.fields.name")} for="agent-name" error={errors().name}>
              <Input id="agent-name" value={v.name} onInput={(e) => onName(e.currentTarget.value)} />
            </Field>
            <Field
              label={t("agentForm.fields.key")}
              for="agent-key"
              error={errors().key}
              hint={t("agentForm.fields.keyHint")}
            >
              <Input
                id="agent-key"
                class="font-mono"
                value={v.key}
                readOnly={editing()}
                onInput={(e) => (setKeyTouched(true), setV("key", e.currentTarget.value))}
              />
            </Field>
          </div>
          <Field label={t("agentForm.fields.description")} for="agent-desc" error={errors().description}>
            <Textarea
              id="agent-desc"
              rows={2}
              value={v.description}
              onInput={(e) => setV("description", e.currentTarget.value)}
            />
          </Field>
          <Show when={canEnhance()}>
            <ImproveWithAI
              description={v.description}
              name={v.name}
              agentKey={editing() ? v.key : undefined}
              onSuggest={suggest}
            />
          </Show>
          <Field
            label={t("agentForm.fields.harness")}
            error={errors().harness_key}
            hint={t("agentForm.fields.harnessHint")}
          >
            <Select
              aria-label={t("agentForm.fields.harness")}
              options={HARNESS.map((h) => ({ value: h.value, label: t(`agentForm.harness.${h.label}`) }))}
              value={v.harness_key}
              onChange={(x) => setV("harness_key", x)}
            />
          </Field>
          <AgentModelFields
            model={v.model}
            effort={v.effort}
            onChange={(model, effort) => setV({ model, effort })}
            errors={{ model: errors().model, effort: errors().effort }}
          />
          <Show when={admin()}>
            <CheckField
              id="agent-designer"
              label={t("agentForm.designer.label")}
              hint={t("agentForm.designer.hint")}
              checked={v.can_propose_agents}
              onChange={(x) => setV("can_propose_agents", x)}
            />
          </Show>
          <CheckList
            label={t("agentForm.fields.teams")}
            options={teamOptions()}
            value={v.team_ids}
            onChange={(x) => setV("team_ids", x)}
            error={errors().team_ids}
            empty={teams.isSuccess ? <NoTeams admin={admin()} /> : undefined}
          />
          <Show when={skills.isSuccess && skills.data?.length}>
            <CheckList
              label={t("agentForm.fields.skills")}
              value={v.skills}
              onChange={(x) => setV("skills", x)}
              options={(skills.data ?? []).map((k) => ({ value: k.key, label: k.name, hint: k.description }))}
            />
          </Show>
          <AgentProfileFields
            values={v}
            set={(k, x) => setV(k, x)}
            open={profileOpen()}
            onToggle={setProfileOpen}
          />
          <FormError text={formError()} />
        </form>
        <FormFooter form="agent-form" pending={save.isPending} editing={editing()} onCancel={close} />
      </D.DialogContent>
    </D.Dialog>
  );
}
