/** Read a text/event-stream body (fetch streaming, so we can send Authorization headers). */
export type SseMessage = { event: string; data: string; id?: string };

/**
 * Yields one message per event block. `onChunk` runs for every chunk received, comment lines such as
 * `: ping` included, so a watchdog can tell a quiet stream from a dead one.
 */
export async function* readSse(
  body: ReadableStream<Uint8Array>,
  onChunk?: () => void,
): AsyncGenerator<SseMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      onChunk?.();
      buf += decoder.decode(value, { stream: true });
      let idx: number;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        if (block.startsWith(":")) continue; // comment / heartbeat
        const event = /^event: ?(.*)$/m.exec(block)?.[1];
        const lines = [...block.matchAll(/^data: ?(.*)$/gm)];
        if (event === undefined && lines.length === 0) continue; // e.g. a lone `retry:` line
        const id = /^id: ?(.*)$/m.exec(block)?.[1];
        yield { event: event ?? "message", data: lines.map((m) => m[1]).join("\n"), id };
      }
    }
  } finally {
    // The consumer stopped early (break, throw): close the response instead of leaving it open.
    reader.cancel().catch(() => undefined);
  }
}
