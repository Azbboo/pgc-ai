import type { ApiClientErrorReportRequest, ApiClientErrorReportResponse } from "@pgc-ai/api-contract";
import { request } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useAuthStore";

type Report = {
  message: string;
  stackSummary?: string;
  source: NonNullable<ApiClientErrorReportRequest["source"]>;
  route?: string;
};

const recent = new Map<string, number>();
const windowMs = 60_000;
let generation: number | undefined;

export function resetClientErrorDedup() {
  recent.clear();
}

export function sanitizeErrorRoute(raw: string): string {
  return sanitizeErrorText(raw.split(/[?#]/, 1)[0].trim(), 160) || "/";
}

export function sanitizeErrorText(raw: string, maxLen: number): string {
  return raw
    .replaceAll("\0", "")
    .replace(/\bbearer\s+[^\s,;&"']+/gi, "[已隐藏]")
    .replace(/\b[\w-]*(?:token|api[_-]?key|password)["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;&]+)/gi, "[已隐藏]")
    .replace(/eyJ[\w.-]+/g, "[已隐藏]")
    .replace(/\/hooks?\/[^\s?#"']+/gi, "/hook/[已隐藏]")
    .replace(/(?:https?:\/\/|\/)[^\s"']+/gi, (url) => url.split(/[?#]/, 1)[0])
    .slice(0, Math.max(0, maxLen));
}

export function shouldIgnoreClientError(message: string, stack = ""): boolean {
  const text = message.trim();
  if (!text || (!stack.trim() && /^Script error\.?$/i.test(text))) return true;
  if (/ResizeObserver loop|\bAbortError\b|Extension context invalidated/i.test(text)) return true;
  return /(?:chrome|moz|edge|safari-web|safari|ms-browser)-extension:\/\//i.test(text + "\n" + stack);
}

export function reportClientError({ message, stackSummary, source, route }: Report) {
  const { authUser, accessToken, generation: current } = useAuthStore.getState();
  if (!authUser || !accessToken || shouldIgnoreClientError(message, stackSummary)) return;
  if (generation !== current) {
    resetClientErrorDedup();
    generation = current;
  }

  const body: ApiClientErrorReportRequest = {
    route: sanitizeErrorRoute(route ?? (typeof window !== "undefined" ? window.location.pathname : "/")),
    message: sanitizeErrorText(message.trim(), 300),
    source,
    ...(stackSummary ? { stack_summary: sanitizeErrorText(stackSummary, 600) } : {}),
  };
  if (!body.message) return;
  const key = source + ":" + body.route + ":" + body.message.slice(0, 80);
  const now = Date.now();
  for (const [id, time] of recent) {
    if (now - time >= windowMs) recent.delete(id);
    else break;
  }
  if (recent.has(key)) return;
  recent.set(key, now);

  void request<ApiClientErrorReportResponse>("/telemetry/client-error", {
    method: "POST", token: accessToken, body: JSON.stringify(body), skipAuthRefresh: true,
    // Same-origin requests would otherwise send the unredacted query in Referer.
    referrerPolicy: "no-referrer",
  }).catch(() => {});
}
