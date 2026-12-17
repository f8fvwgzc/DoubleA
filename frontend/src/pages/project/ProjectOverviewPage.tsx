import { Show, type ParentProps } from "solid-js";
import { projectStatusLabel } from "~/api/types";
import { ProjectMilestones, day } from "~/components/custom/project/ProjectMilestones";
import { useProjectCtx } from "~/components/custom/project/ProjectContext";
import { ProjectStatusSummary } from "~/components/custom/project/ProjectStatusSummary";
import { tabUrl } from "~/components/custom/project/projectTabs";
import { Progress } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { useLookup } from "~/lib/lookup";

/** One property in the overview's row: a small muted label over its value. */
function Prop(props: ParentProps<{ label: string }>) {
  return (
    <div class="flex min-w-0 flex-col gap-1">
      <dt class="text-xs text-muted-foreground">{props.label}</dt>
      <dd class="flex min-h-5 min-w-0 items-center gap-2 text-sm">{props.children}</dd>
    </div>
  );
}

/** "/project/:id" — the Overview tab (R85): properties, description, issues by status, milestones. */
export default function ProjectOverviewPage() {
  const ctx = useProjectCtx();
  const l = useLookup();
  const p = ctx.project;
  const lead = () => l.user(p().lead_id)?.name;
  return (
    <div class="mx-auto flex w-full max-w-4xl flex-col gap-8 px-4 py-6 sm:px-6">
      <dl class="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-5">
        <Prop label={t("project.overview.status")}>
          <span class="truncate">{projectStatusLabel(p().status)}</span>
        </Prop>
        <Prop label={t("issues.project.lead")}>
          <span class="truncate" classList={{ "text-muted-foreground": !lead() }}>
            {lead() ?? t("project.overview.none")}
          </span>
        </Prop>
        <Prop label={t("project.overview.start")}>
          <Show when={p().start_date} fallback={<span class="text-muted-foreground">—</span>}>
            {(d) => <time datetime={d()}>{day(d())}</time>}
          </Show>
        </Prop>
        <Prop label={t("issues.project.target")}>
          <Show when={p().target_date} fallback={<span class="text-muted-foreground">—</span>}>
            {(d) => <time datetime={d()}>{day(d())}</time>}
          </Show>
        </Prop>
        <Prop label={t("issues.project.progress")}>
          <Progress value={p().progress} class="h-1.5 w-20" />
          <span class="text-xs text-muted-foreground tabular-nums">
            {fmtNumber(p().progress, { style: "percent" })}
          </span>
        </Prop>
      </dl>
      <section class="flex flex-col gap-2">
        <h2 class="sr-only">{t("project.overview.description")}</h2>
        <Show
          when={p().description}
          fallback={<p class="text-sm text-muted-foreground">{t("project.overview.noDescription")}</p>}
        >
          {(d) => <p class="max-w-prose text-sm leading-relaxed whitespace-pre-wrap">{d()}</p>}
        </Show>
      </section>
      <ProjectStatusSummary
        issues={ctx.issues()}
        loading={ctx.loading()}
        workHref={tabUrl(ctx.base(), "work")}
      />
      <ProjectMilestones milestones={p().milestones} issues={ctx.issues()} />
    </div>
  );
}
