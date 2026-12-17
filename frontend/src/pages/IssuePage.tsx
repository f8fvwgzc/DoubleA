import { createEffect, createMemo, createSignal, on, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { isTemp } from "~/api/cache";
import { useUpdateIssue } from "~/api/mutations/issues";
import { useIssues } from "~/api/queries/issues";
import { Agentic } from "~/components/custom/common/Agentic";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { IssueComments } from "~/components/custom/issue/IssueComments";
import { IssueFiles } from "~/components/custom/issue/IssueFiles";
import { IssueProperties } from "~/components/custom/issue/IssueProperties";
import { IssueTasks } from "~/components/custom/issue/IssueTasks";
import { IssueRuns } from "~/components/custom/runs/IssueRuns";
import { Skeleton } from "~/components/ui/misc";
import { Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { projectUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";

/**
 * Local text of one issue field. It follows the server (realtime, refetches, own saves) only while the
 * user has no unsaved edit, so a list update never wipes what is being typed. Another issue starts fresh.
 */
function useDraft(id: () => string | undefined, server: () => string) {
  const [value, setValue] = createSignal("");
  let base = ""; // the server text the field last took
  createEffect(
    on([id, server], ([cur, v], prev) => {
      if (prev?.[0] !== cur || value() === base) setValue(v);
      base = v;
    }),
  );
  return [value, setValue] as const;
}

/** "/issue/:identifier" — read from the local issue cache, so it opens instantly. */
export default function IssuePage() {
  const params = useParams();
  const s = useSession();
  const l = useLookup();
  const issues = useIssues(s.wsId);
  const update = useUpdateIssue();
  // A row still being created has no identifier and no server id yet: nothing to open.
  const issue = () => issues.data?.find((i) => i.identifier === params.identifier && !isTemp(i.id));
  const id = createMemo(() => issue()?.id);
  const savedTitle = createMemo(() => issue()?.title ?? "");
  const savedDesc = createMemo(() => issue()?.description ?? "");
  const [title, setTitle] = useDraft(id, savedTitle);
  const [desc, setDesc] = useDraft(id, savedDesc);
  const save = (field: "title" | "description", value: string) => {
    const i = issue();
    if (!i || (i[field] ?? "") === value) return;
    if (field === "title" && !value.trim()) {
      setTitle(i.title); // a title can't be empty: show the saved one again
      return;
    }
    update.mutate({ id: i.id, patch: { [field]: value } });
  };
  usePageMeta(() => {
    const i = issue();
    const team = l.team(i?.team_id);
    const project = l.project(i?.project_id);
    return {
      title: i ? `${i.identifier} ${i.title}` : (params.identifier ?? ""),
      crumbs: [
        ...(team ? [{ label: team.name, href: `/team/${team.key}` }] : []),
        ...(project ? [{ label: project.name, href: projectUrl(project) }] : []),
      ],
    };
  });
  return (
    <Show
      when={issue()}
      fallback={
        <Show
          when={issues.isPending}
          fallback={<EmptyState title={t("issues.page.notFound")} hint={t("issues.page.notFoundHint")} />}
        >
          <div aria-busy="true" class="flex min-h-full flex-col lg:flex-row">
            <div class="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-4 p-8">
              <span class="sr-only">{t("routes.loading")}</span>
              <Skeleton class="h-8 w-2/3" />
              <Skeleton class="h-24 w-full" />
              <Skeleton class="h-4 w-1/4" />
              <Skeleton class="h-6 w-1/2" />
              <Skeleton class="h-6 w-2/5" />
            </div>
            <div class="flex w-full flex-col gap-3 border-l p-4 lg:w-72">
              <Skeleton class="h-6 w-3/4" />
              <Skeleton class="h-6 w-2/3" />
              <Skeleton class="h-6 w-1/2" />
            </div>
          </div>
        </Show>
      }
    >
      {(i) => (
        <div class="flex min-h-full flex-col lg:flex-row">
          <article class="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 p-8">
            <input
              aria-label={t("issues.page.title")}
              class="bg-transparent text-2xl font-semibold outline-none"
              value={title()}
              readOnly={s.readOnly()}
              onInput={(e) => setTitle(e.currentTarget.value)}
              onBlur={() => save("title", title())}
              // Not the Enter that confirms an IME conversion (Japanese input): that would save half a title.
              onKeyDown={(e) =>
                e.key === "Enter" && !e.isComposing && e.keyCode !== 229 && e.currentTarget.blur()
              }
            />
            <Textarea
              aria-label={t("issues.page.description")}
              rows={5}
              class="border-none px-0 shadow-none focus-visible:ring-0"
              placeholder={t("issues.page.descriptionPlaceholder")}
              value={desc()}
              readOnly={s.readOnly()}
              onInput={(e) => setDesc(e.currentTarget.value)}
              onBlur={() => save("description", desc())}
            />
            <IssueTasks issueId={i().id} />
            <IssueFiles issueId={i().id} />
            <Agentic>
              <IssueRuns issueId={i().id} />
              <p class="text-xs text-muted-foreground">{t("issues.page.agentHint")}</p>
            </Agentic>
            <IssueComments issueId={i().id} />
          </article>
          <IssueProperties issue={i()} />
        </div>
      )}
    </Show>
  );
}
