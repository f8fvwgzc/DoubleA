import { createSignal, onMount, Show } from "solid-js";
import type { LoginOut } from "~/api/types";
import { Card, CardContent } from "~/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "~/components/ui/tabs";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { notice } from "./notice";
import { RolePicker } from "./RolePicker";
import { SignInForm } from "./SignInForm";
import { SignUpForm } from "./SignUpForm";

/**
 * Sign In / Sign Up tabs (R60), then the role picker when the user holds more than one login role.
 * A notice from the Microsoft callback shows on top and takes focus, so a screen reader reads it.
 */
export function LoginCard() {
  const [pick, setPick] = createSignal<LoginOut | null>(null);
  const [back, setBack] = createSignal(false);
  let noticeEl: HTMLParagraphElement | undefined;
  onMount(() => noticeEl?.focus());
  return (
    <Card class="w-full max-w-sm shadow-lg shadow-black/5 dark:shadow-black/30">
      <CardContent>
        <Show
          when={pick()}
          fallback={
            <div class="flex flex-col gap-5">
              <div class="flex flex-col gap-1.5">
                <h1 class="text-xl font-semibold tracking-tight">{t("auth.welcome")}</h1>
                <p class="text-sm text-balance text-muted-foreground">{t("auth.tagline")}</p>
              </div>
              <Show when={notice()}>
                {(n) => (
                  <p
                    ref={(el) => (noticeEl = el)}
                    tabindex="-1"
                    role={n().kind === "error" ? "alert" : "status"}
                    class={cn(
                      "rounded-md px-3 py-2 text-sm outline-none",
                      n().kind === "error"
                        ? "bg-destructive/10 text-destructive"
                        : "bg-muted text-foreground",
                    )}
                  >
                    {n().text()}
                  </p>
                )}
              </Show>
              {/* Changing tabs ends the "back from the role picker" focus: a tab switch keeps focus on the tab. */}
              <Tabs defaultValue="signin" onChange={() => setBack(false)} class="flex flex-col gap-4">
                <TabsList class="w-full">
                  <TabsTrigger value="signin">{t("auth.signIn")}</TabsTrigger>
                  <TabsTrigger value="signup">{t("auth.signUp")}</TabsTrigger>
                </TabsList>
                <TabsContent value="signin">
                  <SignInForm onPick={setPick} autofocus={back()} />
                </TabsContent>
                <TabsContent value="signup">
                  <SignUpForm />
                </TabsContent>
              </Tabs>
            </div>
          }
        >
          {(r) => (
            <RolePicker
              roles={r().roles}
              selectionToken={r().selection_token!}
              onBack={() => {
                setBack(true); // focus returns to the email field, not to the top of the page
                setPick(null);
              }}
            />
          )}
        </Show>
      </CardContent>
    </Card>
  );
}
