import { For, Show, type JSX } from "solid-js";
import { A } from "@solidjs/router";
import type { Issue } from "~/api/types";
import { t } from "~/i18n";
import { projectUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { DeleteIssueButton } from "./DeleteIssueButton";
import { AssigneeMenu, EstimateMenu, PriorityMenu, StatusMenu } from "./IssueMenus";
import { IterationMenu } from "./IterationMenu";

function Row(props: { label: string; children: JSX.Element }) {
  return (
    <div class="flex min-h-8 items-center gap-2 text-sm">
      <span class="w-20 shrink-0 text-muted-foreground">{props.label}</span>
      <div class="min-w-0 flex-1">{props.children}</div>
    </div>
  );
}

/** Right-hand property panel of the issue page (Linear layout). */
export function IssueProperties(props: { issue: Issue }) {
  const s = useSession();
  const l = useLookup();
  const ro = () => s.readOnly();
  const project = () => l.project(props.issue.project_id);
  const team = () => l.team(props.issue.team_id);
  return (
    <aside class="flex w-full flex-col gap-1 border-l p-4 lg:w-72" aria-label={t("issues.props.label")}>
      <Row label={t("issues.props.status")}>
        <StatusMenu issue={props.issue} showLabel disabled={ro()} />
      </Row>
      <Row label={t("issues.props.priority")}>
        <PriorityMenu issue={props.issue} showLabel disabled={ro()} />
      </Row>
      <Row label={t("issues.props.assignee")}>
        <AssigneeMenu issue={props.issue} showLabel disabled={ro()} />
      </Row>
      <Row label={t("issues.props.estimate")}>
        <EstimateMenu issue={props.issue} showLabel disabled={ro()} />
      </Row>
      <Row label={t("issues.props.team")}>
        <Show when={team()}>{(tm) => <A href={`/team/${tm().key}`}>{tm().name}</A>}</Show>
      </Row>
      <Row label={t("issues.props.project")}>
        <Show when={project()}>
          {(p) => (
            <A href={projectUrl(p())} class="inline-flex items-center gap-1.5">
              <span class="size-2 rounded-full" style={{ background: p().color }} />
              {p().name}
            </A>
          )}
        </Show>
      </Row>
      <Row label={t("iterations.issue.label")}>
        <IterationMenu issue={props.issue} disabled={ro()} />
      </Row>
      <Row label={t("issues.props.labels")}>
        <div class="flex flex-wrap gap-1">
          <For
            each={props.issue.labels}
            fallback={<span class="text-muted-foreground">{t("issues.props.none")}</span>}
          >
            {(lb) => (
              <span class="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs">
                <span class="size-2 rounded-full" style={{ background: lb.color }} />
                {lb.name}
              </span>
            )}
          </For>
        </div>
      </Row>
      <Show when={!ro()}>
        <DeleteIssueButton issue={props.issue} teamKey={team()?.key} />
      </Show>
    </aside>
  );
}
