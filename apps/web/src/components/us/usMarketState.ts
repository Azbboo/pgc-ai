import type { ApiUsExpirationItem, ApiUsQuoteBundleResponse } from "@pgc-ai/api-contract";
import type { UsCycleFilter } from "@/stores/useTerminalStore";

export function validQuote(quote?: ApiUsQuoteBundleResponse) {
  return quote && quote.source_mode !== "unavailable" && Number.isFinite(quote.price) && quote.price > 0
    ? quote
    : null;
}

type Quote = ApiUsQuoteBundleResponse;
function time(row?: Quote | null) {
  if (!row) return 0;
  if (row.updated_ts_ms && row.updated_ts_ms > 0 && Number.isFinite(row.updated_ts_ms))
    return row.updated_ts_ms;
  return row.timestamp_et && /(?:Z|[+-]\d\d:?\d\d)$/i.test(row.timestamp_et)
    ? Date.parse(row.timestamp_et) || 0
    : 0;
}

// A quote may remain readable after a disconnect. It must lose its live status.
export function aged<T extends { source_mode?: string; is_delayed?: boolean; delay_minutes?: number }>(
  row: T,
  stamp: number,
  now: number
): T {
  if (row.source_mode === "historical" || row.source_mode === "snapshot" || row.source_mode === "unavailable")
    return row;
  const delay = Number.isFinite(row.delay_minutes) ? Math.max(0, row.delay_minutes ?? 0) : 0;
  const grace = row.is_delayed === false ? 120_000 : (delay + 3) * 60_000;
  if (!stamp || stamp - now > 60_000) return { ...row, source_mode: "unverified", is_delayed: true };
  return now - stamp > grace ? { ...row, source_mode: "historical", is_delayed: true } : row;
}

export function latestQuote(
  symbol: string | undefined,
  bundle: Quote | undefined,
  streamed: Quote | undefined,
  now: number
) {
  const q = bundle?.symbol === symbol ? validQuote(bundle) : null;
  const tick = streamed?.symbol === symbol ? validQuote(streamed) : null;
  const active =
    tick && time(tick) > time(q) && time(tick) <= now + 60_000 ? aged(tick, time(tick), now) : null;
  const show =
    active?.source_mode === "historical" && q && q.source_mode !== "historical" && time(q) > 0
      ? q
      : (active ?? q);
  const price = show ? aged(show, time(show), now) : null;
  return {
    price,
    tick:
      price === active && active?.source_mode === "advanced_live" && active.is_delayed === false
        ? active
        : null,
  };
}

export function marketStatus(
  data?: { source_mode?: string; is_delayed?: boolean; delay_minutes?: number } | null
) {
  if (!data || data.source_mode === "unavailable") return "暂无行情";
  if (data.source_mode === "mixed") return "多种行情来源";
  if (data.source_mode === "unverified") return "时间待核";
  if (data.source_mode === "historical" || data.source_mode === "snapshot") return "历史快照";
  if (data.is_delayed === false && data.source_mode !== "starter_delayed") return "实时行情";
  return data.delay_minutes && data.delay_minutes > 0 ? `延迟 ${data.delay_minutes} 分钟` : "延迟行情";
}

export function matchesCycle(exp: ApiUsExpirationItem, cycle: UsCycleFilter) {
  if (cycle === "0DTE") return exp.dte === 0;
  if (cycle === "ALL" || exp.cycle_type === cycle) return true;
  if (cycle === "WEEKLY") return Boolean(exp.is_weekly);
  return Boolean(exp.is_monthly);
}

export function resolveExpiry(
  expirations: ApiUsExpirationItem[],
  cycle: UsCycleFilter,
  selected: string | null
) {
  const matches = expirations.filter((exp) => matchesCycle(exp, cycle));
  return matches.find((exp) => exp.expiration === selected)?.expiration ?? matches[0]?.expiration;
}

/** A socket heartbeat confirms the connection only. Derive freshness from trade timestamps. */
export function streamStatus(ticks: Record<string, Quote>, connected: boolean, now: number) {
  if (!connected) return { label: "暂无推送", fresh: false, live: false };
  const modes = new Set<string>();
  let valid = false;
  for (const [symbol, row] of Object.entries(ticks)) {
    if (row.symbol !== symbol || !validQuote(row)) continue;
    valid = true;
    const current = aged(row, time(row), now);
    if (["historical", "unverified", "snapshot"].includes(current.source_mode ?? "")) continue;
    if (current.is_delayed === false && current.source_mode !== "advanced_live") continue;
    modes.add(marketStatus(current));
  }
  if (!modes.size) return { label: valid ? "推送待更新" : "暂无推送", fresh: false, live: false };
  const label = modes.size === 1 ? [...modes][0] : "时效不一";
  const live = label === "实时行情";
  return { label: live ? "实时" : label, fresh: true, live };
}
