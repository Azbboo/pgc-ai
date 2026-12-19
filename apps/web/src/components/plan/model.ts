import type { ApiTodayPlanItem, ApiTodayPlanEdit } from "@pgc-ai/api-contract";
import type { Plan } from "@/components/trade/journal";
import type { DeskChange } from "@/lib/todayPlan";
import { SEAL_LABELS } from "@/components/screener/auctionTableHelpers";

export type Item = ApiTodayPlanItem;
export type Levels = Partial<ApiTodayPlanEdit>;
export type Save = (change: DeskChange) => Promise<boolean>;
export const filters = [
  ["all", "全部"], ["formal", "正式预案"], ["watch", "观察备选"],
  ["ai_pending", "AI 待核对"], ["warning", "竞价预警"],
] as const;
export const orders = [
  ["default", "默认优先"], ["auction", "09:25 涨幅"], ["after", "竞后强弱"], ["added", "最新加入"],
] as const;
export type Filter = typeof filters[number][0];
export type Order = typeof orders[number][0];
export const seal = (row: Item) => SEAL_LABELS[row.seal_state ?? ""]?.label ?? "—";
export const number = (n?: number | null) => n != null && Number.isFinite(n) ? n.toFixed(2) : "—";
export const pct = (n?: number | null) => n != null && Number.isFinite(n) ? (n > 0 ? "+" : "") + number(n) + "%" : "—";
export const tone = (n?: number | null) => !n || !Number.isFinite(n) ? "" : n > 0 ? "rise" : "fall";
export const code = (symbol: string) => symbol.split(".")[0];

export function pastedCodes(text: string) {
  const parts = text.trim().toUpperCase().split(/[\s,，、;；]+/).filter(Boolean);
  return parts.length && parts.every((s) => /^\d{6}(?:\.(?:SH|SZ|BJ))?$/.test(s)) ? [...new Set(parts)] : [];
}

const priority = { formal: 0, ai_pending: 1, watch: 2 };
export function visibleRows(rows: Item[], filter: Filter, order: Order) {
  const value = (row: Item) => {
    if (order === "auction") return row.auc_pct_chg;
    if (order === "after") return row.after_auc_pct;
    if (order === "added") return row.added_at ? Date.parse(row.added_at) : null;
    return -priority[row.tier];
  };
  const score = (r: Item) => Number.isFinite(value(r)) ? Number(value(r)) : -Infinity;
  return rows.filter((r) => filter === "all" || (filter === "warning"
    ? r.auction_warning || r.tail_hard_block : r.tier === filter))
    .sort((a, b) => score(b) - score(a));
}

export function asPlan(row: Item): Plan {
  return {
    symbol: row.symbol, name: row.name, id: row.formal_plan_id ?? "", version: row.book?.version ?? "",
    source: row.origin_label, status: row.trigger_label, goal: row.note ?? "",
    low: row.low ?? null, high: row.high ?? null, stop: row.stop ?? null, target: row.target ?? null,
    book: (row.book ?? undefined) as Plan["book"],
    selection: (row.selection ?? undefined) as Plan["selection"],
  };
}

export function initialLevels(row: Item): Levels {
  return {
    low: row.low ?? null, high: row.high ?? null, stop: row.stop ?? null, target: row.target ?? null,
    planned_pct: row.planned_pct ?? null, note: row.note ?? "",
  };
}
