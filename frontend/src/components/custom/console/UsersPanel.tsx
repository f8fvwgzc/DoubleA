import { For, Show } from "solid-js";
import { createStore } from "solid-js/store";
import { zUserCreate } from "~/api/gen/zod.gen";
import { useAdminUsers, useCreateUser } from "~/api/queries/console";
import { FieldError } from "~/components/custom/common/FieldError";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { toast } from "~/stores/toast";
import { Avatar } from "../common/Avatar";
import { createFieldErrors, INVALID } from "../org/fieldErrors";

const KEYS = ["email", "name", "password"] as const;
type Key = (typeof KEYS)[number];
const EMPTY = { email: "", name: "", password: "", admin: false };
// A function, so messages follow the language at submit time.
const schema = () => zUserCreate.extend({ name: z.string().trim().min(1, t("console.required")).max(200) });

/** platform_admin: every account on the platform, people and agents (R23). */
export function UsersPanel() {
  const list = useAdminUsers();
  const create = useCreateUser();
  const e = createFieldErrors("user", KEYS);
  const [f, setF] = createStore({ ...EMPTY });
  const inputs: Partial<Record<Key, HTMLInputElement>> = {};
  // Focus the first invalid field, so its message is read out (a click leaves focus on the button).
  const focusInvalid = () => {
    const k = e.first();
    if (k) inputs[k]?.focus();
  };

  const submit = (ev: SubmitEvent) => {
    ev.preventDefault();
    const body = { email: f.email.trim(), name: f.name, password: f.password, is_platform_admin: f.admin };
    const r = check(schema(), body);
    if (!r.ok) {
      e.show(r.errors);
      return focusInvalid();
    }
    create.mutate(r.data, {
      onSuccess: (u) => {
        setF({ ...EMPTY });
        e.reset();
        toast.success(t("console.user.done", u.email));
      },
      onError: (err) => {
        e.fail(err);
        focusInvalid();
      },
    });
  };

  const field = (k: Key, label: string, width: string, type = "text") => (
    <div class={`flex flex-col gap-1 ${width}`}>
      <Input
        ref={(el) => (inputs[k] = el)}
        type={type}
        class={INVALID}
        autocomplete={k === "password" ? "new-password" : "off"}
        placeholder={label}
        aria-label={label}
        aria-invalid={!!e.of(k)}
        aria-describedby={e.id(k)}
        value={f[k]}
        onInput={(ev) => {
          setF(k, ev.currentTarget.value);
          e.clear(k);
        }}
      />
      <FieldError id={e.msgId(k)} message={e.of(k)} />
    </div>
  );

  return (
    <section class="flex flex-col gap-4" aria-label={t("console.users")}>
      <form onSubmit={submit} novalidate class="flex flex-col gap-1">
        <div class="flex flex-wrap items-start gap-2">
          {field("email", t("console.user.email"), "w-56", "email")}
          {field("name", t("console.user.name"), "w-44")}
          {field("password", t("console.user.password"), "w-44", "password")}
          <label class="flex h-9 items-center gap-1.5 text-sm">
            <input
              type="checkbox"
              checked={f.admin}
              onChange={(ev) => setF("admin", ev.currentTarget.checked)}
            />
            {t("console.user.platformAdmin")}
          </label>
          <Button type="submit" disabled={create.isPending}>
            {t("console.user.create")}
          </Button>
        </div>
        <FieldError id={e.msgId("_form")} message={e.of("_form")} alert />
      </form>
      <div class="flex flex-col">
        <For each={list.data}>
          {(u) => (
            <div class="flex items-center gap-3 border-b py-2 text-sm">
              <Avatar name={u.name} size="sm" />
              <span class="font-medium">{u.name}</span>
              <span class="text-muted-foreground">{u.email}</span>
              <span class="ml-auto flex gap-1">
                <Show when={u.kind === "agent"}>
                  <Badge variant="secondary">{t("console.user.agent")}</Badge>
                </Show>
                <Show when={u.is_platform_admin}>
                  <Badge>{t("console.user.platformAdmin")}</Badge>
                </Show>
                <Show when={!u.is_active}>
                  <Badge variant="outline">{t("console.user.disabled")}</Badge>
                </Show>
              </span>
            </div>
          )}
        </For>
        <Show when={list.isPending}>
          <div class="flex flex-col gap-2 py-2" aria-busy="true">
            <Skeleton class="h-7 w-full" />
            <Skeleton class="h-7 w-full" />
            <Skeleton class="h-7 w-2/3" />
          </div>
        </Show>
        <Show when={list.isSuccess && !list.data.length}>
          <p class="py-2 text-sm text-muted-foreground">{t("console.user.empty")}</p>
        </Show>
      </div>
    </section>
  );
}
