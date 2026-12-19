import { advisorPatch, readable, type AdvisorThoughtState } from "@/components/advisor/advisorTypes";
import { requestOwner, requireRequestOwner } from "@/lib/httpClient";
import { openAdvisorStream } from "@/lib/tradingAgentApi";

/** Read line-framed diagnosis updates and preserve partial UTF-8 characters across chunks. */
export async function readDiagnosis(
  body: ReadableStream<Uint8Array>,
  onUpdate: (text: string, engine?: string) => void,
  onState?: (state: AdvisorThoughtState, text: string) => void
) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let text = "";
  let state: AdvisorThoughtState = {};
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
        if (payload === "[DONE]" && (text.trim() || state.degraded)) {
          onUpdate(readable(text), engine);
          return;
        }
        const data = JSON.parse(payload);
        for (const [kind, value] of Object.entries(data)) {
          if (value && typeof value === "object") {
            state = { ...state, ...advisorPatch(state, kind, value as Record<string, unknown>) };
            if (kind === "done" && typeof data.done.reply === "string") text = data.done.reply;
            if (kind === "degraded") text = "";
            onState?.(state, readable(text));
          }
        }
        if (typeof data.meta?.engine_mode === "string") engine = data.meta.engine_mode;
        if (data.error) throw new Error("Incomplete response");
        if (typeof data.replace === "string") {
          text = data.replace;
          engine = undefined;
          onUpdate(readable(text));
        }
        if (typeof data.delta === "string") {
          text += data.delta;
          if (text) onUpdate(readable(text), undefined);
        }
      }
      if (done) throw new Error("Incomplete response");
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally {
    reader.releaseLock();
  }
}

export async function streamDiagnosis(
  body: unknown,
  token: string,
  signal: AbortSignal,
  update: (text: string, engine?: string, state?: AdvisorThoughtState) => void
) {
  const owner = requestOwner();
  const res = await openAdvisorStream("/agents/diagnose/stream", body, token, signal);
  if (!res.body) throw Error("未取得诊股回答");
  function accept(text: string, engine?: string, state?: AdvisorThoughtState) {
    requireRequestOwner(owner);
    if (!signal.aborted) update(text, engine, state);
  }
  await readDiagnosis(res.body, accept, (state, text) => accept(text, undefined, state));
}
