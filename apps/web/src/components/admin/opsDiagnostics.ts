import { sanitizeErrorText } from "@/lib/clientErrorTelemetry";

// Diagnostic strings can originate in third-party scripts or older clients.
export function opsText(raw: string, max = 300) {
  return sanitizeErrorText(raw, max)
    .replace(/https?:\/\//gi, "")
    .replace(/DuckDB|Redis|JWT|API|JSON|WebSocket|Webhook|SSRF|Polygon|Massive|OPRA|MeoZ|ErrorBoundary|HTTP|工程/gi, "服务")
    .replace(/\[object Object\]|\b(?:NaN|undefined|Infinity)\b/g, "未知");
}

export function opsTime(value: string) {
  const time = new Date(value);
  if (!Number.isFinite(time.getTime())) return "时间未知";
  return time.toLocaleString("zh-CN", {
    month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  });
}
