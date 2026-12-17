import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import type { Picked } from "~/lib/files";
import { toast } from "~/stores/toast";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Attachment } from "../types";

/** How an upload batch went: new files, files that were already here (same name, place and bytes), failures. */
export type UploadResult = { added: number; same: number; failed: { name: string; error: string }[] };

const PARALLEL = 3;

/** Tell the user what an upload batch did; re-uploading the same file adds nothing (R78). */
export function reportUpload(r: UploadResult) {
  const parts = [r.added && t("issues.files.added", r.added), r.same && t("issues.files.same", r.same)];
  const text = parts.filter(Boolean).join(" · ");
  if (r.failed.length) toast.error(t("issues.files.failed", r.failed.length, r.failed[0].error));
  if (r.added) toast.success(text);
  else if (r.same) toast.info(t("issues.files.nothingNew", r.same));
}

/** Upload files (or a folder) to an issue, or to one of its tasks. Same file again → `deduplicated` (R78). */
export function useUploadAttachments(issueId: () => string) {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationKey: ["attachments", issueId()],
    mutationFn: async ({
      files,
      taskId,
      onProgress,
    }: {
      files: Picked[];
      taskId?: string;
      onProgress?: (done: number, total: number) => void;
    }): Promise<UploadResult> => {
      const out: UploadResult = { added: 0, same: 0, failed: [] };
      let next = 0;
      let done = 0;
      const one = (p: Picked): Promise<Attachment> => {
        const body = { file: p.file, path: p.path ?? null };
        return taskId
          ? ok(sdk.uploadToTask({ path: { task_id: taskId }, body }))
          : ok(sdk.upload({ path: { issue_id: issueId() }, body }));
      };
      const worker = async () => {
        while (next < files.length) {
          const p = files[next++];
          try {
            const a = await one(p);
            if (a.deduplicated) out.same++;
            else out.added++;
          } catch (e) {
            out.failed.push({ name: p.path ?? p.file.name, error: (e as Error).message });
          }
          onProgress?.(++done, files.length);
        }
      };
      await Promise.all(Array.from({ length: Math.min(PARALLEL, files.length) }, worker));
      return out;
    },
    onSettled: () => qc.invalidateQueries({ queryKey: keys.attachments(issueId()) }),
  }));
}

/** Remove an upload; the list drops it at once and comes back on failure. */
export function useDeleteAttachment(issueId: () => string) {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationFn: (id: string) => ok(sdk.deleteAttachment({ path: { attachment_id: id } })),
    onMutate: async (id) => {
      const key = keys.attachments(issueId());
      await qc.cancelQueries({ queryKey: key });
      const before = qc.getQueryData<Attachment[]>(key);
      qc.setQueryData<Attachment[]>(key, (l = []) => l.filter((a) => a.id !== id));
      return { key, before };
    },
    onError: (_e, _id, ctx) => ctx && qc.setQueryData(ctx.key, ctx.before),
    onSettled: () => qc.invalidateQueries({ queryKey: keys.attachments(issueId()) }),
  }));
}

/** Download with the session token (a plain link would not carry it) and save under the file's name. */
export async function downloadAttachment(a: Pick<Attachment, "id" | "filename">) {
  const blob = (await ok(sdk.download({ path: { attachment_id: a.id }, parseAs: "blob" }))) as Blob;
  const url = URL.createObjectURL(blob);
  const link = Object.assign(document.createElement("a"), { href: url, download: a.filename });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
