/** Files picked in an <input> or dropped on the page, with their path inside a folder (R77). */

export type Picked = { file: File; path?: string };

export const MAX_FILES = 500;
export const MAX_BYTES = 20 * 1024 * 1024; // work-svc refuses larger uploads (413)
const SKIP_DIRS = new Set([".git", "node_modules", "__pycache__", ".venv", ".idea", ".vscode"]);
const SKIP_FILES = new Set([".DS_Store", "Thumbs.db", "desktop.ini"]);

const keep = (p: Picked) => {
  const parts = (p.path ?? p.file.name).split("/");
  return !SKIP_FILES.has(parts.at(-1)!) && !parts.slice(0, -1).some((d) => SKIP_DIRS.has(d));
};

/** From a file or folder input (a folder input gives each file's `webkitRelativePath`). */
export const fromInput = (list: FileList | null): Picked[] =>
  Array.from(list ?? [])
    .map((file) => ({ file, path: file.webkitRelativePath || undefined }))
    .filter(keep);

/** An upload's name as the user sees it: its path inside the folder, else the file name. */
export const nameOf = (a: { path?: string | null; filename: string }) => a.path ?? a.filename;

/** sha256 → names: the same bytes under several names are stored and indexed once (R78). */
export function namesBySha(list: { sha256?: string | null; path?: string | null; filename: string }[]) {
  const m = new Map<string, string[]>();
  for (const a of list) if (a.sha256) m.set(a.sha256, [...(m.get(a.sha256) ?? []), nameOf(a)]);
  return m;
}

const fileOf = (e: FileSystemFileEntry) => new Promise<File>((res, rej) => e.file(res, rej));
const batchOf = (r: FileSystemDirectoryReader) =>
  new Promise<FileSystemEntry[]>((res, rej) => r.readEntries(res, rej));

/** Dropped files and folders; folders are walked (a dropped `docs/` gives `docs/a.md`, …). */
export async function fromDrop(dt: DataTransfer): Promise<Picked[]> {
  const entries = Array.from(dt.items)
    .map((i) => i.webkitGetAsEntry?.())
    .filter((e): e is FileSystemEntry => !!e);
  if (!entries.length) return fromInput(dt.files);
  const out: Picked[] = [];
  const walk = async (e: FileSystemEntry, dir: string): Promise<void> => {
    if (out.length > MAX_FILES) return;
    if (e.isFile) {
      const file = await fileOf(e as FileSystemFileEntry);
      out.push({ file, path: dir ? `${dir}/${file.name}` : undefined });
    } else if (e.isDirectory && !SKIP_DIRS.has(e.name)) {
      const reader = (e as FileSystemDirectoryEntry).createReader();
      const path = dir ? `${dir}/${e.name}` : e.name;
      for (let batch = await batchOf(reader); batch.length; batch = await batchOf(reader)) {
        for (const child of batch) await walk(child, path);
      }
    }
  };
  for (const e of entries) await walk(e, "");
  return out.filter(keep);
}
