/** Read line-framed diagnosis updates and preserve partial UTF-8 characters across chunks. */
export async function readDiagnosis(
  body: ReadableStream<Uint8Array>,
  onUpdate: (text: string, engine?: string) => void
) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  let engine: string | undefined;
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = done ? "" : (lines.pop() ?? "");
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (!payload) continue;
        if (payload === "[DONE]" && text.trim()) {
          onUpdate(text, engine);
          return;
        }
        const data = JSON.parse(payload);
        if (typeof data.meta?.engine_mode === "string") engine = data.meta.engine_mode;
        if (data.error) throw new Error("Incomplete response");
        if (typeof data.replace === "string") {
          text = data.replace;
          engine = undefined;
          onUpdate(text);
        }
        if (typeof data.delta === "string") {
          text += data.delta;
          if (text) onUpdate(text, undefined);
        }
      }
      if (done) throw new Error("Incomplete response");
    }
  } finally {
    reader.releaseLock();
  }
}
