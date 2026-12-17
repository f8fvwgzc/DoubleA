import { createSignal, Show } from "solid-js";
import { zRepositoryCreate } from "~/api/gen/zod.gen";
import { useRepoActions } from "~/api/mutations/org";
import { FieldError } from "~/components/custom/common/FieldError";
import { Button } from "~/components/ui/button";
import { Input, Label } from "~/components/ui/input";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { toast } from "~/stores/toast";
import { createFieldErrors, INVALID } from "./fieldErrors";

type Provider = "github" | "local";

/** Connect a GitHub repository (through the GitHub App) or, in local dev, a folder. */
export function ConnectRepoForm() {
  const a = useRepoActions();
  const e = createFieldErrors("repo", ["full_name", "local_path"]);
  const [provider, setProvider] = createSignal<Provider>("github");
  const [name, setName] = createSignal("");
  const [path, setPath] = createSignal("");
  // Focus the first invalid field after a failed submit, so its message is read out (SignInForm pattern).
  const els: Partial<Record<"full_name" | "local_path", HTMLInputElement>> = {};
  const focusFirst = () => {
    const k = e.first();
    if (k) els[k]?.focus();
  };

  const schema = () =>
    zRepositoryCreate.extend({
      full_name: z
        .string()
        .max(200)
        .regex(/^[\w.-]+\/[\w.-]+$/, t("org.repos.nameInvalid")),
      local_path:
        provider() === "local" ? z.string().trim().min(2, t("org.repos.folderRequired")).max(1000) : z.null(),
    });

  const submit = (ev: SubmitEvent) => {
    ev.preventDefault();
    const local = provider() === "local";
    const r = check(schema(), { provider: provider(), full_name: name(), local_path: local ? path() : null });
    if (!r.ok) {
      e.show(r.errors);
      return focusFirst();
    }
    a.connect.mutate(r.data, {
      onSuccess: () => {
        setName("");
        setPath("");
        e.reset();
        toast.success(t("org.repos.connected"));
      },
      onError: (err) => {
        e.fail(err);
        focusFirst();
      },
    });
  };

  return (
    <form class="flex flex-col gap-2" novalidate onSubmit={submit}>
      <div class="flex flex-wrap items-start gap-2">
        <div class="flex flex-col gap-1.5">
          <Label>{t("org.repos.source")}</Label>
          <Select
            aria-label={t("org.repos.source")}
            class="w-36"
            value={provider()}
            onChange={(v) => {
              setProvider(v);
              e.reset();
            }}
            options={[
              { value: "github" as Provider, label: t("org.repos.github") },
              { value: "local" as Provider, label: t("org.repos.local") },
            ]}
          />
        </div>
        <div class="flex min-w-48 flex-1 flex-col gap-1.5">
          <Label for="repo-name">
            {provider() === "github" ? t("org.repos.fullName") : t("org.repos.label")}
          </Label>
          <Input
            id="repo-name"
            ref={(el) => (els.full_name = el)}
            class={INVALID}
            placeholder="acme/api"
            aria-invalid={!!e.of("full_name")}
            aria-describedby={e.id("full_name")}
            value={name()}
            onInput={(ev) => {
              setName(ev.currentTarget.value.trim());
              e.clear("full_name");
            }}
          />
          <FieldError id={e.msgId("full_name")} message={e.of("full_name")} />
        </div>
        <Show when={provider() === "local"}>
          <div class="flex min-w-64 flex-1 flex-col gap-1.5">
            <Label for="repo-path">{t("org.repos.folder")}</Label>
            <Input
              id="repo-path"
              ref={(el) => (els.local_path = el)}
              class={INVALID}
              placeholder="/Users/me/code/api"
              aria-invalid={!!e.of("local_path")}
              aria-describedby={e.id("local_path")}
              value={path()}
              onInput={(ev) => {
                setPath(ev.currentTarget.value.trim());
                e.clear("local_path");
              }}
            />
            <FieldError id={e.msgId("local_path")} message={e.of("local_path")} />
          </div>
        </Show>
        <Button type="submit" class="mt-5" disabled={a.connect.isPending}>
          {t("org.repos.connect")}
        </Button>
      </div>
      <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
    </form>
  );
}
