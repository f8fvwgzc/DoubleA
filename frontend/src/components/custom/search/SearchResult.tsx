import { Show } from "solid-js";
import { A } from "@solidjs/router";
import type { Project, SearchHit } from "~/api/types";
import { Badge } from "~/components/ui/badge";
import { t } from "~/i18n";
import { issueUrl, projectUrl, taskUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import type en from "~/i18n/en/search";

type Kind = keyof typeof en.kind;
const WORK = new Set(["Issue", "Task", "Comment", "Project", "Milestone"]);

/** The hit's kind in the UI language; kinds the dictionary doesn't know show as sent. */
function kindLabel(kind: string): string {
  const label = t(`search.kind.${kind as Kind}`);
  return typeof label === "string" ? label : kind;
}

/** Where a hit opens, by public id (R79): issues, tasks and projects; code hits show path:line (no code viewer yet). */
function href(h: SearchHit, project: (id: string) => Project | undefined): string | undefined {
  if (h.kind === "Issue" && h.identifier) return issueUrl(h.identifier);
  if (h.kind === "Task" && h.identifier) return taskUrl(h.identifier);
  const p = h.kind === "Project" ? project(h.id) : undefined;
  return p && projectUrl(p);
}

export function SearchResult(props: { hit: SearchHit }) {
  const l = useLookup();
  const h = () => props.hit;
  const link = () => href(h(), l.project);
  const where = () => (h().path ? `${h().path}${h().line ? `:${h().line}` : ""}` : undefined);
  const body = (
    <div class="flex flex-col gap-1 rounded-md px-3 py-2 hover:bg-accent">
      <div class="flex items-center gap-2">
        <Badge variant={WORK.has(h().kind) ? "secondary" : "outline"}>{kindLabel(h().kind)}</Badge>
        <span class="truncate text-sm font-medium">{h().title}</span>
        <Show when={where()}>
          <code class="ml-auto truncate text-xs text-muted-foreground">{where()}</code>
        </Show>
      </div>
      <Show when={h().snippet}>
        <p class="line-clamp-2 text-xs whitespace-pre-wrap text-muted-foreground">{h().snippet}</p>
      </Show>
    </div>
  );
  return (
    <li>
      <Show when={link()} fallback={body}>
        {(to) => <A href={to()}>{body}</A>}
      </Show>
    </li>
  );
}
