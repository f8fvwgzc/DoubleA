import { createMemo, createSignal, For, Show } from "solid-js";
import { FolderUp, Paperclip } from "lucide-solid";
import { reportUpload, useDeleteAttachment, useUploadAttachments } from "~/api/mutations/attachments";
import { useAttachments, useTasks } from "~/api/queries/issues";
import type { Attachment } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { fromDrop, fromInput, MAX_BYTES, MAX_FILES, nameOf, namesBySha, type Picked } from "~/lib/files";
import { useSession } from "~/lib/session";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { FileRow } from "./FileRow";

/** "Attach to" value for the issue itself (Kobalte treats "" as no selection). */
const WHOLE = "issue";

/** Files of an issue and its tasks: upload files or a whole folder (pick or drop), download, remove (R77). */
export function IssueFiles(props: { issueId: string }) {
  const s = useSession();
  const files = useAttachments(() => props.issueId);
  const tasks = useTasks(() => props.issueId);
  const upload = useUploadAttachments(() => props.issueId);
  const remove = useDeleteAttachment(() => props.issueId);
  const [target, setTarget] = createSignal(WHOLE);
  const [dragging, setDragging] = createSignal(false);
  const [progress, setProgress] = createSignal<[number, number]>();
  let pickFiles: HTMLInputElement | undefined;
  let pickFolder: HTMLInputElement | undefined;

  const taskTitle = (id?: string | null) => (id ? tasks.data?.find((x) => x.id === id)?.title : undefined);
  const targets = () => [
    { value: WHOLE, label: t("issues.files.wholeIssue") },
    ...(tasks.data ?? []).map((x) => ({ value: x.id, label: x.title })),
  ];
  const sorted = createMemo(() => (files.data ?? []).toSorted((a, b) => nameOf(a).localeCompare(nameOf(b))));
  const bySha = createMemo(() => namesBySha(files.data ?? []));
  const same = (a: Attachment) => (bySha().get(a.sha256 ?? "") ?? []).filter((n) => n !== nameOf(a));

  const send = (picked: Picked[]) => {
    if (!picked.length || s.readOnly()) return;
    if (picked.length > MAX_FILES) return toast.error(t("issues.files.tooMany", MAX_FILES));
    const big = picked.filter((p) => p.file.size > MAX_BYTES);
    if (big.length) toast.error(t("issues.files.tooBig", big.map((p) => p.path ?? p.file.name).join(", ")));
    const ok = picked.filter((p) => p.file.size <= MAX_BYTES);
    if (!ok.length) return;
    setProgress([0, ok.length]);
    upload.mutate(
      {
        files: ok,
        taskId: target() === WHOLE ? undefined : target(),
        onProgress: (d, n) => setProgress([d, n]),
      },
      {
        onSuccess: reportUpload,
        onError: (e) => toast.error(e.message),
        onSettled: () => setProgress(undefined),
      },
    );
  };
  const onPick = (e: Event & { currentTarget: HTMLInputElement }) => {
    send(fromInput(e.currentTarget.files));
    e.currentTarget.value = ""; // picking the same file again fires change again
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer) void fromDrop(e.dataTransfer).then(send);
  };
  const ask = async (a: Attachment) => {
    const yes = await confirm({
      title: t("issues.files.removeTitle"),
      description: t("issues.files.removeDesc", nameOf(a)),
      confirmLabel: t("issues.files.removeConfirm"),
      destructive: true,
    });
    if (yes)
      remove.mutate(a.id, {
        onSuccess: () => toast.success(t("issues.files.removed")),
        onError: (e) => toast.error(e.message),
      });
  };

  return (
    // Drop zone; the upload buttons are the keyboard path (same exemption as IssueBoard).
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <section
      aria-label={t("issues.files.label")}
      class={cn(
        "flex flex-col gap-2 rounded-lg border border-transparent transition-colors",
        dragging() && "border-dashed border-primary bg-primary/5",
      )}
      onDragOver={(e) => {
        if (s.readOnly() || !e.dataTransfer?.types.includes("Files")) return;
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setDragging(false)}
      onDrop={onDrop}
    >
      <div class="flex flex-wrap items-center gap-2">
        <h3 class="text-sm font-medium">
          {t("issues.files.heading")}
          <Show when={files.data?.length}>
            {" "}
            <span class="ml-1 text-muted-foreground tabular-nums">{files.data!.length}</span>
          </Show>
        </h3>
        <Show when={!s.readOnly()}>
          <div class="ml-auto flex flex-wrap items-center gap-2">
            <Show when={tasks.data?.length}>
              <Select
                class="h-8 w-44"
                aria-label={t("issues.files.attachTo")}
                options={targets()}
                value={target()}
                onChange={setTarget}
              />
            </Show>
            <Button
              variant="outline"
              size="sm"
              disabled={upload.isPending}
              onClick={() => pickFiles?.click()}
            >
              <Paperclip class="size-4" /> {t("issues.files.uploadFiles")}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={upload.isPending}
              onClick={() => pickFolder?.click()}
            >
              <FolderUp class="size-4" /> {t("issues.files.uploadFolder")}
            </Button>
          </div>
          <input ref={(el) => (pickFiles = el)} type="file" multiple hidden onChange={onPick} />
          <input
            ref={(el) => ((pickFolder = el), (el.webkitdirectory = true))}
            type="file"
            hidden
            onChange={onPick}
          />
        </Show>
      </div>
      <Show when={progress()}>
        {(p) => (
          <output class="block text-xs text-muted-foreground">
            {t("issues.files.uploading", p()[0], p()[1])}
          </output>
        )}
      </Show>
      <Show
        when={!files.isPending || props.issueId.startsWith("temp-")}
        fallback={<Skeleton class="h-10 w-full" />}
      >
        <Show
          when={sorted().length}
          fallback={
            <p
              class={cn(
                "rounded-md border border-dashed px-3 py-4 text-center text-sm text-muted-foreground",
                dragging() && "border-primary text-foreground",
              )}
            >
              {dragging()
                ? t("issues.files.drop")
                : s.readOnly()
                  ? t("issues.files.emptyReadOnly")
                  : t("issues.files.empty")}
            </p>
          }
        >
          <ul class="flex flex-col">
            <For each={sorted()}>
              {(a) => (
                <FileRow
                  file={a}
                  same={same(a)}
                  taskTitle={taskTitle(a.task_id)}
                  readOnly={s.readOnly()}
                  onRemove={ask}
                />
              )}
            </For>
          </ul>
        </Show>
      </Show>
    </section>
  );
}
