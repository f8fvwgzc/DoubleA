import { For, Show } from "solid-js";
import { createStore } from "solid-js/store";
import { zWorkspaceCreate } from "~/api/gen/zod.gen";
import { useAdminWorkspaces, useCreateWorkspace } from "~/api/queries/console";
import { FieldError } from "~/components/custom/common/FieldError";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtDate } from "~/i18n/format";
import * as z from "zod";
import { check } from "~/lib/form";
import { toast } from "~/stores/toast";
import { createFieldErrors, INVALID } from "../org/fieldErrors";

const KEYS = ["name", "slug", "admin_email"] as const;
type Key = (typeof KEYS)[number];
const EMPTY = { name: "", slug: "", admin_email: "" };
const slugify = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
// A function, so messages follow the language at submit time.
const schema = () =>
  zWorkspaceCreate.extend({
    name: z.string().trim().min(1, t("console.required")).max(200),
    slug: z.string().regex(/^[a-z0-9][a-z0-9-]{1,78}$/, t("console.ws.slugInvalid")),
    admin_email: z.email().nullish(),
  });

/** platform_admin: list and create workspaces. The admin email becomes its workspace_admin. */
export function WorkspacesPanel() {
  const list = useAdminWorkspaces();
  const create = useCreateWorkspace();
  const e = createFieldErrors("ws", KEYS);
  const [f, setF] = createStore({ ...EMPTY });
  const inputs: Partial<Record<Key, HTMLInputElement>> = {};
  // Focus the first invalid field, so its message is read out (a click leaves focus on the button).
  const focusInvalid = () => {
    const k = e.first();
    if (k) inputs[k]?.focus();
  };

  const submit = (ev: SubmitEvent) => {
    ev.preventDefault();
    const r = check(schema(), { name: f.name, slug: f.slug, admin_email: f.admin_email.trim() || null });
    if (!r.ok) {
      e.show(r.errors);
      return focusInvalid();
    }
    create.mutate(r.data, {
      onSuccess: (w) => {
        setF({ ...EMPTY });
        e.reset();
        toast.success(t("console.ws.done", w.name));
      },
      onError: (err) => {
        e.fail(err);
        focusInvalid();
      },
    });
  };

  const change = (k: Key, v: string) => {
    if (k === "name") setF({ name: v, slug: slugify(v) });
    else setF(k, v);
    e.clear(k);
  };

  const field = (k: Key, label: string, width: string, type = "text") => (
    <div class={`flex flex-col gap-1 ${width}`}>
      <Input
        ref={(el) => (inputs[k] = el)}
        type={type}
        class={INVALID}
        placeholder={label}
        aria-label={label}
        aria-invalid={!!e.of(k)}
        aria-describedby={e.id(k)}
        value={f[k]}
        onInput={(ev) => change(k, ev.currentTarget.value)}
      />
      <FieldError id={e.msgId(k)} message={e.of(k)} />
    </div>
  );

  return (
    <section class="flex flex-col gap-4" aria-label={t("console.workspaces")}>
      <form onSubmit={submit} novalidate class="flex flex-col gap-1">
        <div class="flex flex-wrap items-start gap-2">
          {field("name", t("console.ws.namePlaceholder"), "w-48")}
          {field("slug", t("console.ws.slug"), "w-40")}
          {field("admin_email", t("console.ws.adminEmail"), "w-72", "email")}
          <Button type="submit" disabled={create.isPending}>
            {t("console.ws.create")}
          </Button>
        </div>
        <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
      </form>
      <table class="w-full text-sm">
        <thead class="text-left text-xs text-muted-foreground">
          <tr class="border-b">
            <th class="py-2 font-medium">{t("console.ws.name")}</th>
            <th class="font-medium">{t("console.ws.slug")}</th>
            <th class="font-medium">{t("console.ws.created")}</th>
          </tr>
        </thead>
        <tbody>
          <For each={list.data}>
            {(w) => (
              <tr class="border-b">
                <td class="py-2 font-medium">{w.name}</td>
                <td class="text-muted-foreground">{w.slug}</td>
                <td class="text-muted-foreground">{fmtDate(w.created_at)}</td>
              </tr>
            )}
          </For>
        </tbody>
      </table>
      <Show when={list.isPending}>
        <div class="flex flex-col gap-2" aria-busy="true">
          <Skeleton class="h-6 w-full" />
          <Skeleton class="h-6 w-full" />
          <Skeleton class="h-6 w-2/3" />
        </div>
      </Show>
      <Show when={list.isSuccess && !list.data.length}>
        <p class="text-sm text-muted-foreground">{t("console.ws.empty")}</p>
      </Show>
    </section>
  );
}
