import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import { failed } from "./feedback";
import type {
  GitHubAppIn,
  OpenAiKeyIn,
  OpenAiModelsIn,
  OrgSettings,
  RepositoryCreate,
  SecretKind,
} from "../types";

/** Save / clear Organization settings. The server answers with hints only. */
export function useSaveSetting() {
  const qc = useQueryClient();
  const s = useSession();
  const ws = () => ({ path: { ws_id: s.wsId()! } });
  const done = (o: OrgSettings) => qc.setQueryData(keys.orgSettings(s.wsId()!), o);
  return {
    /** Base URL + key; the server lists the models first, so a wrong key is refused. */
    openai: createMutation(() => ({
      mutationFn: (body: OpenAiKeyIn) => ok(sdk.setOpenai({ ...ws(), body })),
      onSuccess: done,
    })),
    refreshModels: createMutation(() => ({
      mutationFn: () => ok(sdk.refreshOpenaiModels(ws())),
      onSuccess: done,
      onError: (e) => failed(t("sync.failed.modelsRefresh"), e),
    })),
    /**
     * Enabled models, their reasoning efforts and the default: the only ones agents may use (R59). The server
     * asks the provider about each new model and effort first (a few seconds; 422 names a level a model does
     * not take). The toasts live here, not in `mutate()`, so they still show when the page was left meanwhile.
     */
    models: createMutation(() => ({
      mutationFn: (body: OpenAiModelsIn) => ok(sdk.setOpenaiModels({ ...ws(), body })),
      onSuccess: (o, body) => {
        done(o);
        toast.success(t("org.models.saved", body.models?.length ?? 0));
      },
      onError: (e) => failed(t("sync.failed.modelsSave"), e),
    })),
    github: createMutation(() => ({
      mutationFn: (body: GitHubAppIn) => ok(sdk.setGithubApp({ ...ws(), body })),
      onSuccess: done,
    })),
    clear: createMutation(() => ({
      mutationFn: (kind: SecretKind) => ok(sdk.clearSetting({ path: { ws_id: s.wsId()!, kind } })),
      onSuccess: () => qc.invalidateQueries({ queryKey: keys.orgSettings(s.wsId()!) }),
    })),
  };
}

const repo = (id: string) => ({ path: { repo_id: id } });

/** Connect, sync and remove repositories. Indexing runs in context-svc; status arrives by realtime. */
export function useRepoActions() {
  const qc = useQueryClient();
  const s = useSession();
  const refresh = () => qc.invalidateQueries({ queryKey: keys.repos(s.wsId()!) });
  return {
    connect: createMutation(() => ({
      mutationFn: (body: RepositoryCreate) => ok(sdk.connectRepository({ path: { ws_id: s.wsId()! }, body })),
      onSuccess: refresh,
    })),
    sync: createMutation(() => ({
      mutationFn: (id: string) => ok(sdk.syncRepository(repo(id))),
      onSuccess: refresh,
    })),
    remove: createMutation(() => ({
      mutationFn: (id: string) => ok(sdk.removeRepository(repo(id))),
      onSuccess: refresh,
    })),
  };
}
