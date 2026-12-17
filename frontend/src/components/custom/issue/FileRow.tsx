import { Show } from "solid-js";
import { Download, FileText, Trash2 } from "lucide-solid";
import { downloadAttachment } from "~/api/mutations/attachments";
import type { Attachment } from "~/api/types";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { fmtDateTime, fmtNumber, fmtRelative } from "~/i18n/format";
import { toast } from "~/stores/toast";

const fmtSize = (bytes: number) =>
  bytes < 1024
    ? fmtNumber(bytes, { style: "unit", unit: "byte", unitDisplay: "narrow" })
    : bytes < 1024 * 1024
      ? fmtNumber(bytes / 1024, {
          style: "unit",
          unit: "kilobyte",
          unitDisplay: "narrow",
          maximumFractionDigits: 1,
        })
      : fmtNumber(bytes / 1024 / 1024, {
          style: "unit",
          unit: "megabyte",
          unitDisplay: "narrow",
          maximumFractionDigits: 1,
        });

/** One uploaded file: folder path, task, size and time; download, and remove when the user may edit. */
export function FileRow(props: {
  file: Attachment;
  /** Other names in this issue with the same bytes (stored and indexed once, R78). */
  same: string[];
  taskTitle?: string;
  readOnly: boolean;
  onRemove: (a: Attachment) => void;
}) {
  const folder = () => {
    const parts = props.file.path?.split("/") ?? [];
    return parts.length > 1 ? `${parts.slice(0, -1).join("/")}/` : "";
  };
  const download = () => downloadAttachment(props.file).catch((e: Error) => toast.error(e.message));
  return (
    <li class="group flex items-center gap-3 rounded-md px-2 py-1.5 text-sm hover:bg-accent/50">
      <FileText class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <div class="flex min-w-0 flex-1 flex-col">
        <button
          type="button"
          class="truncate text-left hover:underline focus-visible:underline focus-visible:outline-none"
          title={props.file.path ?? props.file.filename}
          onClick={download}
        >
          <span class="text-muted-foreground">{folder()}</span>
          <span class="font-medium">{props.file.filename}</span>
        </button>
        <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span class="tabular-nums">{fmtSize(props.file.size)}</span>
          <time datetime={props.file.created_at} title={fmtDateTime(props.file.created_at)}>
            {fmtRelative(props.file.created_at)}
          </time>
          <Show when={props.taskTitle}>
            {(title) => <span class="truncate">{t("issues.files.task", title())}</span>}
          </Show>
          <Show when={props.same.length}>
            <Badge variant="outline" title={t("issues.files.sameContentHint", props.same.join(", "))}>
              {t("issues.files.sameContent")}
            </Badge>
          </Show>
        </div>
      </div>
      <div class="flex shrink-0 items-center transition-opacity pointer-fine:opacity-0 pointer-fine:group-focus-within:opacity-100 pointer-fine:group-hover:opacity-100">
        <Button
          variant="ghost"
          size="icon"
          class="size-7"
          aria-label={t("issues.files.download", props.file.filename)}
          onClick={download}
        >
          <Download class="size-4" />
        </Button>
        <Show when={!props.readOnly}>
          <Button
            variant="ghost"
            size="icon"
            class="size-7 text-muted-foreground hover:text-destructive"
            aria-label={t("issues.files.remove", props.file.filename)}
            onClick={() => props.onRemove(props.file)}
          >
            <Trash2 class="size-4" />
          </Button>
        </Show>
      </div>
    </li>
  );
}
