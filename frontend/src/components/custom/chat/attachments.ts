import { createSignal, onCleanup } from "solid-js";
import { authFetch } from "~/api/client";
import { MAX_BYTES } from "~/lib/files";

/**
 * Files attached to the next message (R82): each one is uploaded as soon as it is picked to
 * POST /agentic/chat-attachments ({ id, name, size, content_type }). Until that route exists the chip
 * says so and the text is still sent: a file never blocks a message.
 */
export type State = "uploading" | "done" | "unavailable" | "failed" | "tooBig" | "tooMany";
export type Upload = { uid: string; file: File; state: State; id?: string };

/** At most this many files per message: work-svc ChatIn.attachment_ids (schemas/agent_chat.py) answers 422 past it. */
export const MAX_ATTACHMENTS = 10;
export const MAX_LABEL = `${Math.round(MAX_BYTES / (1024 * 1024))} MB`;

const UPLOAD_URL = "/api/v1/agentic/chat-attachments";

/** Files that will be sent (or may still be): the ones that count toward MAX_ATTACHMENTS. */
export const sendable = (u: Upload) => u.state === "uploading" || u.state === "done";

export function createAttachments() {
  const [items, setItems] = createSignal<Upload[]>([]);
  const running = new Map<string, { ctl: AbortController; done: Promise<void> }>(); // by uid
  const set = (uid: string, patch: Partial<Upload>) =>
    void setItems((l) => l.map((u) => (u.uid === uid ? { ...u, ...patch } : u)));

  const upload = async (u: Upload, ctl: AbortController): Promise<void> => {
    const body = new FormData();
    body.append("file", u.file);
    try {
      const r = await authFetch(UPLOAD_URL, { method: "POST", body, signal: ctl.signal });
      // 404/405: the R82 route is not deployed yet.
      if (r.status === 404 || r.status === 405) return set(u.uid, { state: "unavailable" });
      if (!r.ok) return set(u.uid, { state: "failed" });
      const out = (await r.json()) as { id?: unknown };
      set(u.uid, typeof out.id === "string" ? { state: "done", id: out.id } : { state: "failed" });
    } catch {
      if (!ctl.signal.aborted) set(u.uid, { state: "failed" });
    } finally {
      running.delete(u.uid);
    }
  };

  /** Files past MAX_ATTACHMENTS (counting the ones already picked) get a "not attached" chip. */
  const add = (files: File[]) => {
    let room = MAX_ATTACHMENTS - items().filter(sendable).length;
    const fresh = files.map((file): Upload => ({
      uid: crypto.randomUUID(),
      file,
      state: file.size > MAX_BYTES ? "tooBig" : room-- > 0 ? "uploading" : "tooMany",
    }));
    setItems((l) => [...l, ...fresh]);
    for (const u of fresh.filter((x) => x.state === "uploading")) {
      const ctl = new AbortController();
      running.set(u.uid, { ctl, done: upload(u, ctl) });
    }
  };
  const remove = (uid: string) => {
    running.get(uid)?.ctl.abort();
    running.delete(uid);
    setItems((l) => l.filter((u) => u.uid !== uid));
  };
  const clear = () => {
    for (const r of running.values()) r.ctl.abort();
    running.clear();
    setItems([]);
  };
  onCleanup(clear);

  return {
    items,
    add,
    remove,
    clear,
    /**
     * The files picked at Enter (`uids`) that made it, for send(), once their uploads finish. A file picked
     * while they upload is not among them: it stays for the next message.
     */
    async settle(uids: ReadonlySet<string>): Promise<{ id: string; name: string }[]> {
      await Promise.all([...running].filter(([uid]) => uids.has(uid)).map(([, r]) => r.done));
      return items()
        .filter((u) => uids.has(u.uid) && u.state === "done" && u.id)
        .map((u) => ({ id: u.id!, name: u.file.name }));
    },
  };
}
export type Attachments = ReturnType<typeof createAttachments>;
