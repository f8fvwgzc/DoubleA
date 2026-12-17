import { createSignal, createUniqueId, For, Show } from "solid-js";
import { Bot } from "lucide-solid";
import { zCommentIn } from "~/api/gen/zod.gen";
import { useAddComment } from "~/api/mutations/tasks";
import { useComments } from "~/api/queries/issues";
import { Button } from "~/components/ui/button";
import { Textarea } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtDateTime, fmtRelative } from "~/i18n/format";
import * as z from "zod";
import { check } from "~/lib/form";
import { isSubmitKey, modKey } from "~/lib/hotkeys";
import { useLookup } from "~/lib/lookup";
import { Avatar } from "../common/Avatar";
import { FieldError } from "../common/FieldError";

/** The generated CommentIn schema, with the body trimmed and messages in the UI language. */
const schema = () =>
  zCommentIn.extend({
    body: z.string().trim().min(1, t("issues.comments.required")).max(20_000, t("issues.comments.tooLong")),
  });

/** Activity thread. Authors are people or agents (both are users, R23). Guests may comment too. */
export function IssueComments(props: { issueId: string }) {
  const l = useLookup();
  const comments = useComments(() => props.issueId);
  const [body, setBody] = createSignal("");
  // Refused (offline, 403, 5xx): the text comes back, ahead of anything typed since. Not into the box
  // of another issue opened meanwhile (this component stays mounted): it could be posted there.
  const add = useAddComment(
    () => props.issueId,
    (text, forIssue) =>
      forIssue === props.issueId && setBody((cur) => (cur.trim() ? `${text}\n\n${cur}` : text)),
  );
  const [error, setError] = createSignal<string>();
  const errorId = createUniqueId();
  const send = (e: Event) => {
    e.preventDefault();
    const r = check(schema(), { body: body() });
    if (!r.ok) return setError(r.errors.body ?? r.errors["_form"]);
    add.mutate(r.data.body);
    setBody("");
  };
  return (
    <section class="flex flex-col gap-3" aria-label={t("issues.comments.label")}>
      <h3 class="text-sm font-medium">{t("issues.comments.heading")}</h3>
      <Show when={comments.isPending && !props.issueId.startsWith("temp-")}>
        <Skeleton class="h-16 w-full" />
      </Show>
      <For each={comments.data}>
        {(c) => {
          const author = () => l.user(c.author_id);
          return (
            <div class="flex gap-3 text-sm">
              <Show when={author()?.kind === "agent"} fallback={<Avatar name={author()?.name} size="sm" />}>
                <Bot class="size-6 rounded-full bg-violet-500/10 p-1 text-violet-500" />
              </Show>
              <div class="flex min-w-0 flex-1 flex-col gap-1 rounded-md border bg-card p-3">
                <div class="flex items-center gap-2 text-xs text-muted-foreground">
                  <span class="font-medium text-foreground">
                    {author()?.name ?? t("issues.comments.someone")}
                  </span>
                  <time datetime={c.created_at} title={fmtDateTime(c.created_at)}>
                    {fmtRelative(c.created_at)}
                  </time>
                </div>
                <p class="whitespace-pre-wrap">{c.body}</p>
              </div>
            </div>
          );
        }}
      </For>
      <form onSubmit={send} class="flex flex-col gap-2">
        <Textarea
          rows={3}
          placeholder={t("issues.comments.placeholder")}
          aria-label={t("issues.comments.newComment")}
          aria-invalid={error() ? true : undefined}
          aria-describedby={error() ? errorId : undefined}
          value={body()}
          onInput={(e) => {
            setBody(e.currentTarget.value);
            setError(undefined);
          }}
          onKeyDown={(e) => isSubmitKey(e) && send(e)}
        />
        <FieldError id={errorId} message={error()} />
        <div class="flex items-center justify-end gap-3">
          <span class="hidden text-xs text-muted-foreground sm:inline">
            {t("issues.comments.sendHint", modKey())}
          </span>
          <Button type="submit" size="sm" disabled={!body().trim()}>
            {t("issues.comments.submit")}
          </Button>
        </div>
      </form>
    </section>
  );
}
