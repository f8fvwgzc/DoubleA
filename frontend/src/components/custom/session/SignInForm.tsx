import { createSignal, onMount, Show } from "solid-js";
import { LoaderCircle } from "lucide-solid";
import { applyToken, login } from "~/api/mutations/session";
import type { LoginOut } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Separator } from "~/components/ui/misc";
import { t } from "~/i18n";
import type { FieldErrors } from "~/lib/form";
import { Field } from "./Field";
import { MicrosoftButton } from "./MicrosoftButton";
import { setNotice } from "./notice";

/** zod + the rules load on first focus (or submit), so they never delay the sign-in screen. */
const rules = () => import("./validation");

/**
 * Email + password, then "or" Microsoft. Validated with zod on submit, then live while fixing.
 * Several login roles → `onPick` opens the role picker. `autofocus`: back from it, focus the email field.
 */
export function SignInForm(props: { onPick: (r: LoginOut) => void; autofocus?: boolean }) {
  const [email, setEmail] = createSignal("");
  const [password, setPassword] = createSignal("");
  const [errors, setErrors] = createSignal<FieldErrors>({});
  const [tried, setTried] = createSignal(false);
  const [busy, setBusy] = createSignal(false);
  let emailEl: HTMLInputElement | undefined;
  let passwordEl: HTMLInputElement | undefined;
  onMount(() => props.autofocus && emailEl?.focus());

  const validate = async () => {
    const { check, signInSchema } = await rules();
    const r = check(signInSchema(), { email: email().trim(), password: password() });
    setErrors(r.ok ? {} : r.errors);
    return r;
  };
  const edit = (set: (v: string) => void) => (e: InputEvent & { currentTarget: HTMLInputElement }) => {
    set(e.currentTarget.value);
    if (tried()) void validate();
  };
  const submit = async (e: SubmitEvent) => {
    e.preventDefault();
    if (busy()) return;
    setTried(true);
    setNotice(null);
    const r = await validate();
    if (!r.ok) return (r.errors.email ? emailEl : passwordEl)?.focus();
    setBusy(true);
    try {
      const out = await login(r.data.email, r.data.password);
      if (out.needs_role_selection) props.onPick(out);
      else if (out.token) await applyToken(out.token);
    } catch (err) {
      const errs = (await rules()).loginErrors(err);
      setErrors(errs);
      if (errs.email) emailEl?.focus();
      else if (errs.password || errs["_form"]) passwordEl?.select();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div class="flex flex-col gap-4">
      <form
        onSubmit={submit}
        onFocusIn={() => void rules()}
        novalidate
        class="flex flex-col gap-4"
        aria-busy={busy()}
      >
        <Field
          ref={(el) => (emailEl = el)}
          id="signin-email"
          type="email"
          label={t("auth.email")}
          placeholder={t("auth.emailPlaceholder")}
          autocomplete="username"
          inputmode="email"
          spellcheck={false}
          required
          value={email()}
          error={errors().email}
          onInput={edit(setEmail)}
        />
        <Field
          ref={(el) => (passwordEl = el)}
          id="signin-password"
          type="password"
          label={t("auth.password")}
          autocomplete="current-password"
          required
          value={password()}
          error={errors().password}
          onInput={edit(setPassword)}
        />
        <Show when={errors()["_form"]}>
          <p role="alert" class="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {errors()["_form"]}
          </p>
        </Show>
        <Button type="submit" class="w-full" disabled={busy()}>
          <Show when={busy()} fallback={t("auth.signIn")}>
            <LoaderCircle class="animate-spin motion-reduce:animate-none" />
            {t("auth.signingIn")}
          </Show>
        </Button>
      </form>
      <div class="flex items-center gap-3 text-xs text-muted-foreground">
        <Separator class="flex-1" />
        {t("auth.or")}
        <Separator class="flex-1" />
      </div>
      <MicrosoftButton />
    </div>
  );
}
