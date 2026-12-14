export function fmtDateStr(raw: string | null | undefined): string {
  if (!raw) return "--";
  const d = new Date(/(Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : raw + "Z");
  if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
  const parts = d.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  return parts.replace(/(\d{2})\s*(\d{2}:\d{2})$/, "$1 $2");
}
