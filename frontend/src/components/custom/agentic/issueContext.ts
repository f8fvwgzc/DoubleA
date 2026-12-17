import { createMemo } from "solid-js";
import { useMatch, useSearchParams } from "@solidjs/router";
import { useIssues, useTasks } from "~/api/queries/issues";
import { useLookup } from "~/lib/lookup";

/**
 * On an issue page, a new chat is about that issue (and its open task, R82) and its project. The task comes
 * from the path, `/issue/ENG-12/task/ENG-12.3` (R85), or from the older `?task=ENG-12.3`.
 */
export function useIssueContext(ws: () => string) {
  const onIssue = useMatch(() => "/issue/:identifier");
  const onTask = useMatch(() => "/issue/:identifier/task/:task");
  const match = () => onTask() ?? onIssue();
  const [params] = useSearchParams<{ task?: string }>();
  const taskRef = () => onTask()?.params.task ?? params.task;
  const lookup = useLookup();
  // The same cached lists the issue page reads (keys.issues, keys.tasks); only asked for on issue pages.
  const issues = useIssues(() => (match() ? ws() : null));
  const issue = createMemo(() => {
    const ref = match()?.params.identifier;
    if (!ref || !issues.isSuccess) return undefined;
    return issues.data.find((x) => x.identifier === ref || x.id === ref);
  });
  const tasks = useTasks(() => (taskRef() ? issue()?.id : undefined));
  return createMemo(() => {
    const i = issue();
    if (!i) return undefined;
    const p = lookup.project(i.project_id);
    const k = tasks.isSuccess ? tasks.data.find((x) => x.identifier === taskRef()) : undefined;
    return {
      issue: { id: i.id, identifier: i.identifier, title: i.title },
      task: k ? { id: k.id, identifier: k.identifier, title: k.title } : null,
      project: p ? { id: p.id, name: p.name } : null,
    };
  });
}
