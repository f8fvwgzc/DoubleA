import { createEffect, createSignal, Show } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { ApiError } from "~/api/client";
import { keys } from "~/api/keys";
import { useExecuteTask } from "~/api/mutations/runs";
import { useRepositories } from "~/api/queries/org";
import type { Task } from "~/api/types";
import { NoAgents } from "~/components/custom/agents/NoAgents";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "~/components/ui/dialog";
import { Label } from "~/components/ui/input";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { AUTO_AGENT, useUsableAgents } from "~/lib/agents/usable";
import { useRunDrawer } from "~/lib/runs/drawer";
import { useSession } from "~/lib/session";

/** "Automatic" in the select: AUTO_AGENT is "", which Kobalte shows as no choice. No agent key has an "@". */
const AUTO_ITEM = "@auto";

const NO_REPO = "none";

/**
 * "Run task": a code run in the sandbox. The server answers 202 `{run_id}` at once, and the live view
 * opens on it. With a repository the agent pushes a branch and opens a PR; without one it saves a patch.
 * "Automatic" (the default) lets the server pick an agent that fits code work (R89: none is built in).
 */
export function RunTaskDialog(props: { task: Task | undefined; onClose: () => void }) {
  const s = useSession();
  const drawer = useRunDrawer();
  const repos = useRepositories(s.wsId);
  const agents = useUsableAgents(s.wsId);
  const qc = useQueryClient();
  const run = useExecuteTask();
  const [repo, setRepo] = createSignal<string>(NO_REPO);
  const [agent, setAgent] = createSignal<string>(AUTO_AGENT);
  // `data` only after success: a pending read would suspend the page behind the dialog.
  const repoList = () => (repos.isSuccess ? repos.data : []);
  createEffect(() => {
    const ready = repoList().filter((r) => r.status === "ready");
    if (props.task && ready.length === 1) setRepo(ready[0].id); // the usual case: one repository
  });
  // A key that is no longer usable (disabled, deleted) falls back to "Automatic".
  const chosen = () => (agents.list().some((a) => a.key === agent()) ? agent() : AUTO_AGENT);
  const agentOptions = () => [
    { value: AUTO_ITEM, label: t("composer.agent.auto") },
    ...agents.list().map((a) => ({ value: a.key, label: a.name })),
  ];
  const repoOptions = () => [
    { value: NO_REPO, label: t("agents.runTask.noRepo") },
    ...repoList().map((r) => ({
      value: r.id,
      label:
        r.status === "ready"
          ? r.full_name
          : t("agents.runTask.repoStatus", r.full_name, t(`org.repos.status.${r.status}`)),
    })),
  ];
  const start = () => {
    const task = props.task;
    if (!task) return;
    const key = chosen();
    run.mutate(
      {
        taskId: task.id,
        agentKey: key === AUTO_AGENT ? undefined : key,
        repositoryId: repo() === NO_REPO ? undefined : repo(),
      },
      {
        onSuccess: (r) => {
          props.onClose();
          drawer.open({ id: r.run_id, number: r.number });
        },
        // No agent can run it (409) or the chosen one is gone (404): read the agents again (NoAgents, the list).
        onError: (e) => {
          const st = e instanceof ApiError ? e.status : 0;
          if (st === 409 || st === 404) void qc.invalidateQueries({ queryKey: keys.agents(s.wsId()!) });
        },
      },
    );
  };
  return (
    <Dialog open={!!props.task} onOpenChange={(o) => !o && props.onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("agents.runTask.title")}</DialogTitle>
          <DialogDescription>
            <Show when={props.task}>
              {(task) => <span class="font-medium text-foreground">{task().title}</span>}
            </Show>
            <br />
            {t("agents.runTask.sandbox")}
          </DialogDescription>
        </DialogHeader>
        <Show when={!agents.none()} fallback={<NoAgents class="rounded-md border" />}>
          <div class="flex flex-col gap-1.5">
            <Label>{t("agents.runTask.agent")}</Label>
            <Select
              aria-label={t("agents.runTask.agent")}
              options={agentOptions()}
              value={chosen() === AUTO_AGENT ? AUTO_ITEM : chosen()}
              onChange={(v) => setAgent(v === AUTO_ITEM ? AUTO_AGENT : v)}
            />
            <p class="text-xs text-muted-foreground">{t("agents.runTask.agentHint")}</p>
          </div>
          <div class="flex flex-col gap-1.5">
            <Label>{t("agents.runTask.repository")}</Label>
            <Select
              aria-label={t("agents.runTask.repository")}
              options={repoOptions()}
              value={repo()}
              onChange={setRepo}
            />
            <p class="text-xs text-muted-foreground">{t("agents.runTask.repoHint")}</p>
          </div>
        </Show>
        <DialogFooter>
          <Button variant="outline" onClick={props.onClose}>
            {t("common.cancel")}
          </Button>
          <Show when={!agents.none()}>
            <Button onClick={start} disabled={run.isPending}>
              {run.isPending ? t("agents.runTask.starting") : t("agents.runTask.submit")}
            </Button>
          </Show>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
