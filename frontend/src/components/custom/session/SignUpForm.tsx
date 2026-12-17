import { createSignal } from "solid-js";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { Field } from "./Field";

const rules = () => import("./validation");

/**
 * Email only (R60). work-svc has no sign-up route yet (the work-svc handler is adding it); until then
 * a valid email gets an honest note instead of a pretend success.
 */
export function SignUpForm() {
  const [email, setEmail] = createSignal("");
  const [error, setError] = createSignal<string>();
  const [tried, setTried] = createSignal(false);
  const [note, setNote] = createSignal(false);
  let emailEl: HTMLInputElement | undefined;

  const validate = async () => {
    const { check, signUpSchema } = await rules();
    const r = check(signUpSchema(), { email: email().trim() });
    setError(r.ok ? undefined : r.errors.email);
    return r.ok;
  };
  const submit = async (e: SubmitEvent) => {
    e.preventDefault();
    setTried(true);
    if (!(await validate())) return emailEl?.focus();
    setNote(true);
  };

  return (
    <form onSubmit={submit} onFocusIn={() => void rules()} novalidate class="flex flex-col gap-4">
      <Field
        ref={(el) => (emailEl = el)}
        id="signup-email"
        type="email"
        label={t("auth.email")}
        placeholder={t("auth.emailPlaceholder")}
        autocomplete="email"
        inputmode="email"
        spellcheck={false}
        required
        value={email()}
        error={error()}
        onInput={(e) => {
          setEmail(e.currentTarget.value);
          setNote(false);
          if (tried()) validate();
        }}
      />
      {/* Always mounted, only the text changes: a live region added with its text is often not read. */}
      <output class="text-sm text-muted-foreground empty:sr-only">
        {note() ? t("auth.signUpClosed") : ""}
      </output>
      <Button type="submit" class="w-full">
        {t("auth.signUp")}
      </Button>
    </form>
  );
}
