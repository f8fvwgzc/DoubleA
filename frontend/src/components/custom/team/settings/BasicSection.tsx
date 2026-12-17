import { createEffect, createSignal, createUniqueId, on } from "solid-js";
import { createStore } from "solid-js/store";
import { failed } from "~/api/mutations/feedback";
import { useUpdateTeam } from "~/api/mutations/teams";
import type { Team } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import { canManageTeam } from "~/lib/iterations";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { ColorSwatches } from "../ColorSwatches";
import { refusal, type Errors } from "../formKit";
import { FormField } from "../FormField";
import { DescriptionField } from "../FormParts";
import { FieldError } from "../../common/FieldError";

/** Basic information (R83): name, color, description. The key is shown but fixed (it is in every issue ID). */
export function BasicSection(props: { team: Team }) {
  const s = useSession();
  const update = useUpdateTeam();
  const [form, setForm] = createStore({ name: "", color: "", description: "" });
  const [errors, setErrors] = createSignal<Errors>({});
  const ids = {
    name: createUniqueId(),
    key: createUniqueId(),
    err: createUniqueId(),
    form: createUniqueId(),
  };
  const allowed = () => canManageTeam(s, props.team);
  createEffect(
    on(
      () => props.team.id,
      () => {
        setForm({
          name: props.team.name,
          color: props.team.color,
          description: props.team.description ?? "",
        });
        setErrors({});
      },
    ),
  );
  const dirty = () =>
    form.name.trim() !== props.team.name ||
    form.color !== props.team.color ||
    form.description.trim() !== (props.team.description ?? "");

  const submit = async (e: Event) => {
    e.preventDefault();
    if (!allowed() || update.isPending || !dirty()) return;
    if (!form.name.trim()) return setErrors({ name: t("iterations.period.required") });
    const body = { name: form.name.trim(), color: form.color, description: form.description.trim() || null };
    try {
      await update.mutateAsync({ id: props.team.id, body });
      toast.success(t("iterations.settings.saved"));
    } catch (err) {
      const shown = refusal(err, {
        fields: ["name", "color", "description"],
        forbidden: t("iterations.settings.forbidden"),
      });
      if (shown) setErrors(shown);
      else failed(t("iterations.settings.failed"), err);
    }
  };

  return (
    <form class="flex max-w-lg flex-col gap-4" onSubmit={submit} aria-busy={update.isPending}>
      <FormField for={ids.name} label={t("org.createTeam.name")} errorId={ids.err} error={errors().name}>
        <Input
          id={ids.name}
          maxLength={200}
          autocomplete="off"
          disabled={!allowed()}
          aria-invalid={errors().name ? true : undefined}
          value={form.name}
          onInput={(e) => setForm("name", e.currentTarget.value)}
        />
      </FormField>
      <FormField
        for={ids.key}
        errorId={`${ids.key}-e`}
        label={t("iterations.settings.key")}
        hint={t("iterations.settings.keyFixed")}
      >
        <Input id={ids.key} class="w-40 font-mono" value={props.team.key} readOnly aria-readonly="true" />
      </FormField>
      <ColorSwatches
        label={t("org.createTeam.color")}
        value={form.color}
        error={errors().color}
        register={() => undefined}
        onChange={(c) => allowed() && setForm("color", c)}
      />
      <DescriptionField
        label={t("org.createTeam.description")}
        placeholder={t("org.createTeam.descriptionPlaceholder")}
        value={form.description}
        error={errors().description}
        register={() => undefined}
        onInput={(v) => setForm("description", v)}
      />
      <FieldError
        id={ids.form}
        alert
        message={errors()["_form"] ?? (allowed() ? undefined : t("iterations.settings.forbidden"))}
      />
      <div>
        <Button type="submit" disabled={!allowed() || !dirty() || update.isPending}>
          {update.isPending ? t("iterations.settings.saving") : t("iterations.settings.save")}
        </Button>
      </div>
    </form>
  );
}
