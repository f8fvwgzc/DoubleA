import { createEffect, createMemo, createSignal, on, Show } from "solid-js";
import { KeyRound } from "lucide-solid";
import { zOpenAiKeyIn } from "~/api/gen/zod.gen";
import { failed } from "~/api/mutations/feedback";
import { useSaveSetting } from "~/api/mutations/org";
import type { OrgSettings } from "~/api/types";
import { FieldError } from "~/components/custom/common/FieldError";
import { Button } from "~/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "~/components/ui/card";
import { Input, Label } from "~/components/ui/input";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { createFieldErrors, INVALID } from "./fieldErrors";
import { ModelPicker } from "./ModelPicker";
import { SecretStatus } from "./SecretStatus";

const DEFAULT_URL = "https://api.openai.com/v1";

/**
 * OpenAI for this workspace (R59; agentic, hidden by NON_AGENTIC): base URL + key, checked by listing
 * models, then the models agents may use. OpenClaw Enterprise (R88) and Codex app-server get only those
 * (oce-svc routes).
 */
export function OpenAIKeyCard(props: { settings?: OrgSettings }) {
  const m = useSaveSetting();
  const e = createFieldErrors("openai", ["base_url", "api_key"]);
  const [url, setUrl] = createSignal(DEFAULT_URL);
  const [key, setKey] = createSignal("");
  const saved = () => props.settings?.openai_api_key.set ?? false;
  // Follow the saved URL, but never over one the admin is typing (refetches come on focus and realtime).
  let edited = false;
  const savedUrl = createMemo(() => props.settings?.openai?.base_url ?? DEFAULT_URL);
  createEffect(on(savedUrl, (u) => !edited && setUrl(u)));

  // A saved key may be kept (empty field); a new connection needs one.
  const schema = () =>
    zOpenAiKeyIn.extend({
      base_url: z.url({ protocol: /^https?$/, error: t("org.openai.urlInvalid") }).max(300),
      api_key: saved()
        ? zOpenAiKeyIn.shape.api_key
        : z
            .string({ error: t("org.openai.keyRequired") })
            .min(8)
            .max(400),
    });

  const save = (ev: SubmitEvent) => {
    ev.preventDefault();
    const r = check(schema(), { base_url: url(), api_key: key() || null });
    if (!r.ok) {
      e.show(r.errors);
      // Focus the first invalid field, so its message is read out (a click leaves focus on the button).
      document.getElementById(r.errors.base_url ? "openai-url" : "openai-key")?.focus();
      return;
    }
    m.openai.mutate(r.data, {
      onSuccess: (o) => {
        edited = false;
        setUrl(o.openai?.base_url ?? url());
        setKey("");
        e.reset();
        toast.success(t("org.openai.connected", o.openai?.catalog.length ?? 0));
      },
      onError: (err) => e.fail(err),
    });
  };

  const remove = async () => {
    const ok = await confirm({
      title: t("org.openai.removeTitle"),
      description: t("org.openai.removeDesc"),
      confirmLabel: t("org.remove"),
      destructive: true,
    });
    if (!ok) return;
    m.clear.mutate("openai_api_key", {
      onSuccess: () => toast.success(t("org.openai.removed")),
      onError: (err) => failed(t("sync.failed.openaiRemove"), err),
    });
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          <KeyRound class="size-4" /> OpenAI
        </CardTitle>
        <CardDescription>{t("org.openai.desc")}</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-4">
        <SecretStatus state={props.settings?.openai_api_key} />
        <form class="flex flex-col gap-3" novalidate onSubmit={save}>
          <div class="grid grid-cols-2 gap-3">
            <div class="flex flex-col gap-1.5">
              <Label for="openai-url">{t("org.openai.baseUrl")}</Label>
              <Input
                id="openai-url"
                type="url"
                class={INVALID}
                aria-invalid={!!e.of("base_url")}
                aria-describedby={e.id("base_url")}
                value={url()}
                onInput={(ev) => {
                  edited = true;
                  setUrl(ev.currentTarget.value.trim());
                  e.clear("base_url");
                }}
              />
              <FieldError id={e.msgId("base_url")} message={e.of("base_url")} />
            </div>
            <div class="flex flex-col gap-1.5">
              <Label for="openai-key">{t("org.openai.apiKey")}</Label>
              <Input
                id="openai-key"
                type="password"
                autocomplete="off"
                class={INVALID}
                placeholder={saved() ? t("org.openai.keepKey") : "sk-…"}
                aria-invalid={!!e.of("api_key")}
                aria-describedby={e.id("api_key")}
                value={key()}
                onInput={(ev) => {
                  setKey(ev.currentTarget.value.trim());
                  e.clear("api_key");
                }}
              />
              <FieldError id={e.msgId("api_key")} message={e.of("api_key")} />
            </div>
          </div>
          <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
          <div class="flex gap-2">
            <Button type="submit" disabled={m.openai.isPending}>
              {m.openai.isPending ? t("org.openai.checking") : t("org.openai.save")}
            </Button>
            <Show when={saved()}>
              <Button variant="outline" disabled={m.clear.isPending} onClick={remove}>
                {t("org.remove")}
              </Button>
            </Show>
          </div>
        </form>
        <Show when={props.settings?.openai}>{(o) => <ModelPicker openai={o()} />}</Show>
      </CardContent>
    </Card>
  );
}
