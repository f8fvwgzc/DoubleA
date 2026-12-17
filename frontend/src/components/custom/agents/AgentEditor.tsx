import { createEffect, createMemo } from "solid-js";
import { failed } from "~/api/mutations/feedback";
import { useAgentDetail } from "~/api/queries/runs";
import { t } from "~/i18n";
import { draftOf, type AgentDraft } from "./agentDraft";
import { AgentFormDialog } from "./AgentFormDialog";

/** Which agent the form is for: `{}` for a new one, `{ key }` to edit one. */
export type EditTarget = { key?: string };

/**
 * Opens the agent form; mount it once per opening (a keyed `<Show>`). Editing starts from
 * `GET /agents/{key}`, because saving replaces every field and the list row lacks most of them.
 */
export function AgentEditor(props: { target: EditTarget; onClose: () => void }) {
  const detail = useAgentDetail(() => props.target.key);
  // Frozen once set: a later refetch must not reset what the person is typing. A fresh mount refetches,
  // so a cached copy is never used; `data` is read only after success (a pending read would suspend the page).
  const draft = createMemo<AgentDraft | undefined>((prev) => {
    if (prev) return prev;
    if (!props.target.key) return {};
    return detail.isSuccess && !detail.isFetching ? draftOf(detail.data, props.target.key) : undefined;
  });
  createEffect(() => {
    // Offline the retry pauses (no error, no data): give up too rather than leave nothing on screen.
    if (props.target.key && !draft() && (detail.isError || detail.isPaused) && !detail.isFetching) {
      failed(t("agentForm.errors.open"), detail.error);
      props.onClose();
    }
  });
  return <AgentFormDialog draft={draft()} onClose={props.onClose} />;
}
