/** Keep infrastructure and feed names out of customer-facing commentary. */
export function maskServiceNames(text: string): string {
  return text.replace(
    /\b(?:DuckDB|Redis|PostgreSQL|FastAPI|WebSocket|MeoZ|Tavily|Bocha|OPRA|Polygon|Massive|API|JSON)\b/gi,
    "资料"
  );
}

// Discard internal codes in snapshot text without hiding market terms such as ETF.
const internalTokens = new Set([
  "severe_dump", "mild_fade", "tail_surge", "tail_ambush", "data_missing", "steady",
  "shadow_ambush_adj", "nan", "undefined", "infinity",
  "duckdb", "redis", "meoz", "api", "json", "object",
]);

export function auctionDisplayText(value?: string): string {
  if (typeof value !== "string") return "";
  const tokens = value.toLowerCase().match(/[a-z_]+/g);
  return tokens?.some((token) => internalTokens.has(token)) ? "" : value.trim();
}
