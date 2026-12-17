import { Show } from "solid-js";
import { t } from "~/i18n";
import { effortLabel, useChatModels } from "~/lib/chat/models";
import { useSession } from "~/lib/session";
import { Field } from "./AgentFormParts";
import { ChoiceSelect, type Choice } from "./ChoiceSelect";

/** "Workspace default" in both selects: null in the form. Not "" (Kobalte shows that as no choice), and no
 * model id starts with "@". */
const DEFAULT = "@default";
const orNull = (v: string) => (v === DEFAULT ? null : v);
/** A stored value that is no longer offered: listed, not pickable. */
const locked = (value: string, label: string): Choice[] => [{ value, label, disabled: true }];

/**
 * The agent's model and effort (R90: OpenClaw Enterprise fixes them per Agent). "Workspace default" comes
 * first; the models are the workspace's enabled ones, the efforts the chosen model's. A stored model or effort
 * that is no longer offered stays selected, shown locked, until the person picks another one.
 */
export function AgentModelFields(props: {
  model: string | null;
  effort: string | null;
  onChange: (model: string | null, effort: string | null) => void;
  errors?: { model?: string; effort?: string };
}) {
  const s = useSession();
  const chat = useChatModels(s.wsId);
  const known = () => chat.find(props.model);
  // The list is empty while loading (or with no OpenAI key): only a loaded list can say a model is off.
  const off = () => !!props.model && !known() && chat.models().length > 0;
  const workspaceDefault = (): Choice => ({ value: DEFAULT, label: t("agentForm.model.default") });
  const models = (): Choice[] => [
    workspaceDefault(),
    ...chat.models().map((m) => ({ value: m.id, label: m.id })),
    ...(props.model && !known()
      ? locked(props.model, off() ? t("agentForm.model.off", props.model) : props.model)
      : []),
  ];
  const efforts = (): Choice[] => {
    if (!props.model) return [workspaceDefault()];
    const offered: string[] = known()?.efforts ?? [];
    const kept = props.effort && !offered.includes(props.effort);
    return [
      workspaceDefault(),
      ...offered.map((e) => ({ value: e, label: effortLabel(e) })),
      ...(kept ? locked(props.effort!, effortLabel(props.effort!)) : []),
    ];
  };
  // Another model drops an effort it does not offer.
  const pickModel = (v: string) => {
    const model = orNull(v);
    const offered: string[] = chat.find(model)?.efforts ?? [];
    props.onChange(model, props.effort && offered.includes(props.effort) ? props.effort : null);
  };
  return (
    <div class="flex flex-col gap-1.5">
      <div class="grid gap-4 sm:grid-cols-2">
        <Field
          label={t("agentForm.model.label")}
          for="agent-model"
          labelId="agent-model-label"
          error={props.errors?.model}
        >
          <ChoiceSelect
            id="agent-model"
            labelledBy="agent-model-label"
            options={models()}
            value={props.model ?? DEFAULT}
            onChange={pickModel}
          />
        </Field>
        <Field
          label={t("agentForm.model.effort")}
          for="agent-effort"
          labelId="agent-effort-label"
          error={props.errors?.effort}
        >
          <ChoiceSelect
            id="agent-effort"
            labelledBy="agent-effort-label"
            options={efforts()}
            value={props.effort ?? DEFAULT}
            onChange={(v) => props.onChange(props.model, orNull(v))}
          />
        </Field>
      </div>
      <p class="text-xs text-muted-foreground">{t("agentForm.model.hint")}</p>
      <Show when={off()}>
        <p class="text-xs text-destructive">{t("agentForm.model.notEnabled")}</p>
      </Show>
    </div>
  );
}
