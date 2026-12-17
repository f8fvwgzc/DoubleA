import { createSignal, Show } from "solid-js";
import { FolderGit2 } from "lucide-solid";
import { zGitHubAppIn } from "~/api/gen/zod.gen";
import { failed } from "~/api/mutations/feedback";
import { useSaveSetting } from "~/api/mutations/org";
import type { OrgSettings } from "~/api/types";
import { FieldError } from "~/components/custom/common/FieldError";
import { Button } from "~/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "~/components/ui/card";
import { Input, Label, Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { createFieldErrors, INVALID } from "./fieldErrors";
import { SecretStatus } from "./SecretStatus";

const FIELDS = ["app_id", "installation_id", "private_key"] as const;
type Field = (typeof FIELDS)[number];
// A function, so messages follow the language at submit time.
const schema = () =>
  zGitHubAppIn.extend({
    app_id: z.string().max(40).regex(/^\d+$/, t("org.github.appIdInvalid")),
    private_key: zGitHubAppIn.shape.private_key.refine(
      (v) => v.includes("PRIVATE KEY"),
      t("org.github.keyInvalid"),
    ),
  });

/** GitHub App: context-svc uses it to snapshot repositories (tarball at the head commit). */
export function GitHubAppCard(props: { settings?: OrgSettings }) {
  const m = useSaveSetting();
  const e = createFieldErrors("gh", FIELDS);
  const [appId, setAppId] = createSignal("");
  const [inst, setInst] = createSignal("");
  const [pem, setPem] = createSignal("");
  // Focus the first invalid field after a failed submit, so its message is read out (SignInForm pattern).
  const els: Partial<Record<Field, HTMLElement>> = {};
  const focusFirst = () => {
    const k = e.first();
    if (k) els[k]?.focus();
  };

  const save = (ev: SubmitEvent) => {
    ev.preventDefault();
    const installation_id = inst() ? Number(inst()) : null;
    const r = check(schema(), { app_id: appId(), private_key: pem(), installation_id });
    if (!r.ok) {
      e.show(r.errors);
      return focusFirst();
    }
    m.github.mutate(r.data, {
      onSuccess: () => {
        setPem("");
        e.reset();
        toast.success(t("org.github.saved"));
      },
      onError: (err) => {
        e.fail(err);
        focusFirst();
      },
    });
  };

  const remove = async () => {
    const ok = await confirm({
      title: t("org.github.removeTitle"),
      description: t("org.github.removeDesc"),
      confirmLabel: t("org.remove"),
      destructive: true,
    });
    if (!ok) return;
    m.clear.mutate("github_app", {
      onSuccess: () => toast.success(t("org.github.removed")),
      onError: (err) => failed(t("sync.failed.githubRemove"), err),
    });
  };

  /** One text input with its label and message. */
  const field = (k: Field, label: string, value: () => string, set: (v: string) => void) => (
    <div class="flex flex-col gap-1.5">
      <Label for={`gh-${k}`}>{label}</Label>
      <Input
        id={`gh-${k}`}
        ref={(el) => (els[k] = el)}
        class={INVALID}
        inputmode="numeric"
        aria-invalid={!!e.of(k)}
        aria-describedby={e.id(k)}
        value={value()}
        onInput={(ev) => {
          set(ev.currentTarget.value.trim());
          e.clear(k);
        }}
      />
      <FieldError id={e.msgId(k)} message={e.of(k)} />
    </div>
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          <FolderGit2 class="size-4" /> {t("org.github.title")}
        </CardTitle>
        <CardDescription>{t("org.github.desc")}</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-3">
        <div class="flex items-center gap-3">
          <SecretStatus state={props.settings?.github_app} />
          <Show when={props.settings?.github_installation_id}>
            {(id) => <span class="text-xs text-muted-foreground">{t("org.github.installation", id())}</span>}
          </Show>
        </div>
        <form class="flex flex-col gap-3" novalidate onSubmit={save}>
          <div class="grid grid-cols-2 gap-3">
            {field("app_id", t("org.github.appId"), appId, setAppId)}
            {field("installation_id", t("org.github.installationId"), inst, setInst)}
          </div>
          <div class="flex flex-col gap-1.5">
            <Label for="gh-pem">{t("org.github.privateKey")}</Label>
            <Textarea
              id="gh-pem"
              ref={(el) => (els.private_key = el)}
              rows={4}
              class={`font-mono text-xs ${INVALID}`}
              placeholder="-----BEGIN RSA PRIVATE KEY-----"
              aria-invalid={!!e.of("private_key")}
              aria-describedby={e.id("private_key")}
              value={pem()}
              onInput={(ev) => {
                setPem(ev.currentTarget.value);
                e.clear("private_key");
              }}
            />
            <FieldError id={e.msgId("private_key")} message={e.of("private_key")} />
          </div>
          <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
          <div class="flex gap-2">
            <Button type="submit" disabled={m.github.isPending}>
              {t("org.save")}
            </Button>
            <Show when={props.settings?.github_app.set}>
              <Button variant="outline" disabled={m.clear.isPending} onClick={remove}>
                {t("org.remove")}
              </Button>
            </Show>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
