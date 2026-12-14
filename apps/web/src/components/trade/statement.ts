import type { ApiReconciliation } from "@pgc-ai/api-contract";
import { amount, tradeTime, type Journal, type Posting, type ReconcileEvent, type Stock } from "./journal";

export const kinds = { opening: "期初持仓", shares: "送转与拆并股", cash: "分红与补扣", history: "对账记录" };
export type Mode = keyof typeof kinds;
export type Draft = {
  stock?: Stock;
  date: string;
  quantity: string;
  previous: string;
  amount: string;
  note: string;
};
export type Metrics = { quantity: number; cost: number; realized: number; cash_income: number };
export type Preview = {
  item: Posting;
  before: Metrics;
  after: Metrics;
  receipt: string;
  committed: boolean;
  journal?: Journal;
};
export type Request = { body: ApiReconciliation; info: Preview };

const validUnits = (raw: string) => /^[1-9]\d{0,8}$/.test(raw.trim());

export function statementEvent(
  mode: Exclude<Mode, "history">,
  d: Draft,
  now = tradeTime()
): ReconcileEvent | string {
  if (!d.stock) return "请从搜索结果中选择股票";
  const { symbol } = d.stock;
  if (!d.date || !Number.isFinite(Date.parse(d.date + "+08:00")) || d.date > now)
    return "请填写已经发生的入账时间";
  const base = { symbol, at: d.date, note: d.note.trim() };
  if (mode !== "cash" && !validUnits(d.quantity)) return "请填写大于零的整数股数";
  if (mode === "shares") {
    if (!validUnits(d.previous)) return "请核对调整前股数";
    if (Number(d.previous) === Number(d.quantity)) return "调整后股数未变化";
    return { ...base, category: mode, previous: Number(d.previous), quantity: Number(d.quantity) };
  }
  const value = d.amount.trim();
  if (!/^-?\d+(\.\d{1,2})?$/.test(value) || !Number.isFinite(Number(value)))
    return "金额请精确到分，不要填写千位分隔符";
  if (mode === "cash") {
    if (!Number(value)) return "请填写实际入账或补扣的非零金额";
    if (Math.abs(Number(value)) > 1e9) return "请核对现金变动金额";
    return { ...base, category: "cash", amount: value };
  }
  if (Number(value) < 0 || Number(value) > 1e12) return "请核对期初持仓总成本";
  return { ...base, category: "opening", amount: value, quantity: Number(d.quantity) };
}

export function describePosting(item: Posting) {
  if (item.category === "opening")
    return amount(item.quantity, false, 0) + " 股 · 总成本 " + amount(Number(item.amount)) + " 元";
  if (item.category === "cash")
    return (Number(item.amount) > 0 ? "入账 " : "补扣 ") + amount(Math.abs(Number(item.amount))) + " 元";
  return amount(item.previous, false, 0) + " 股 → " + amount(item.quantity, false, 0) + " 股";
}

export function cashAmount(items: Posting[]) {
  const rows = items.filter((i) => i.category === "cash");
  return rows.length ? rows.reduce((n, i) => n + Math.round(Number(i.amount) * 100), 0) / 100 : null;
}
