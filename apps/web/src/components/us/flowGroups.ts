import type { ApiUsFlowEventItem as Event } from "@pgc-ai/api-contract";
import { easternStamp, flowEvidence } from "./usSession";

export type Grouping = "underlying" | "expiration" | "option_symbol";
export const groupingNames = { underlying: "标的", expiration: "到期日", option_symbol: "合约" };
export interface Group {
  key: string;
  label: string;
  origin: string;
  day: string;
  rows: Event[];
  premium: number;
  count: number;
  calls: number;
}

export function groupFlows(rows: Event[], field: Grouping) {
  const index = new Map<string, Group>();
  const seen = new Set<string>();
  for (const e of rows) {
    if (!e.event_id || seen.has(e.event_id) || !Number.isFinite(e.notional_usd) || e.notional_usd <= 0)
      continue;
    seen.add(e.event_id);
    const origin = flowEvidence(e);
    const day = easternStamp(e.ts).slice(0, 10) || "日期待核";
    const label = field === "expiration" ? e.underlying + " · " + e.expiration : e[field];
    const key = [origin, day, label].join("|");
    let g = index.get(key);
    if (!g) {
      g = { key, label, origin, day, rows: [], premium: 0, count: 0, calls: 0 };
      index.set(key, g);
    }
    g.rows.push(e);
    g.premium += e.notional_usd;
    g.count += e.size;
    if (e.option_type === "call") g.calls += e.notional_usd;
  }
  return [...index.values()].sort((a, b) => b.premium - a.premium);
}

export function direction(e: Event) {
  if (flowEvidence(e) !== "逐笔汇总") return "方向待核";
  return e.aggressor === "BUY_ASK" ? "靠近卖价" : e.aggressor === "SELL_BID" ? "靠近买价" : "中间成交";
}
