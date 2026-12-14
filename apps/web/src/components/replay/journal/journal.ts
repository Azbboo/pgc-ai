import type { ResearchNoteDraft } from "@/lib/researchNotesApi";
import { changeAt, parseReplay, ranked, type ReplayJournalProps } from "../model";

type Context = Pick<ReplayJournalProps, "dates" | "stocks" | "selected" | "index" | "period">;
type Point = Pick<ResearchNoteDraft, "evidence" | "symbol">;
type NumberValue = number | null | undefined;
export type Prediction = "上升" | "不变" | "下降";

export const shortDay = (day: string) => day.slice(5).replace("-", "/");
export const price = (v: NumberValue) => v != null && Number.isFinite(v) ? v.toFixed(2) : "—";
export const pct = (v: NumberValue) => v != null && Number.isFinite(v) ? (v > 0 ? "+" : "") + v.toFixed(2) + "%" : "—";
export const periodLabel = (period: Context["period"]) => period === 1 ? "单日" : period + "日";

function turnover(amount: NumberValue, before: NumberValue) {
  if (amount == null || !Number.isFinite(amount)) return "缺少成交额记录。";
  if (before != null && before > 0) {
    const change = (amount / before - 1) * 100;
    if (Number.isFinite(change)) {
      if (Math.abs(change) < 0.05) return "成交额与上日基本持平。";
      return "成交额较上日" + (change > 0 ? "增加 " : "减少 ") + Math.abs(change).toFixed(1) + "%。";
    }
  }
  return "当日成交额 " + price(amount) + " 亿。";
}

function heading(rank: number | null, previous: number | null) {
  if (rank == null) return "暂无可比名次";
  if (previous == null) return "观察池第 " + rank + " 位";
  if (previous === rank) return "维持第 " + rank + " 位";
  if (previous === 1) return "从领涨退至第 " + rank + " 位";
  if (rank === 1) return "上升 " + (previous - 1) + " 位，居首";
  return (rank < previous ? "前进 " : "回落 ") + Math.abs(rank - previous) + " 位";
}

export function dayInfo({ stocks, index, dates, selected, period }: Context) {
  const stock = stocks.find(s => s.symbol === selected);
  if (!stock || !dates[index]) return null;
  const bar = stock.bars[index];
  const prior = stock.bars[index - 1];
  const rows = (i: number, span = period) => ranked(stocks, i, span);
  const today = rows(index);
  const rank = today.find(r => r.stock.symbol === selected)?.rank ?? null;
  const dayRate = rows(index, 1).find(r => r.stock.symbol === selected)?.change ?? null;
  const original = bar?.pct_chg;
  const gap = dayRate != null && original != null && Number.isFinite(original) ? Math.abs(dayRate - original) : null;
  const warning = gap != null && gap > 0.05 + 1e-9;
  const history = dates.slice(Math.max(0, index - 6), index + 1).map((day, i) => {
    const at = Math.max(0, index - 6) + i;
    return { day, at, rank: rows(at).find(r => r.stock.symbol === selected)?.rank ?? null };
  });
  const previous = history.at(-2)?.rank ?? null;
  const count = today.filter(r => r.rank != null).length;
  const narrative = rank == null ? "缺少区间收盘价。" : previous != null
    ? shortDay(dates[index - 1]) + " 收盘排第 " + previous + "，" + shortDay(dates[index]) + " 排第 " + rank + "。"
    : "上日无可比名次。";
  const quote = "收盘 " + price(bar?.close) + "　" + periodLabel(period) + " " +
    pct(today.find(r => r.stock.symbol === selected)?.change) + "　" +
    (rank == null ? "暂无名次" : count + " 只可比，第 " + rank + " 位");
  // First two lines are a stable, human-readable bookmark in the private research archive.
  const evidence = [
    "强弱回放 · " + dates[index] + " · " + periodLabel(period),
    "观察池　" + stocks.map(s => s.symbol).join("、"),
    quote,
    "按相邻收盘计算 " + pct(dayRate) + "　原记录 " + pct(original) + (warning ? "（口径有差异）" : ""),
  ].join("\n");
  return { stock, bar, prior, rank, count, history, gap, warning, dayRate, quote, evidence,
    headline: heading(rank, previous), text: narrative + turnover(bar?.amount_yi, prior?.amount_yi) };
}

// Validate private free text too. No route or arbitrary URL comes from the note.
export function bookmark({ evidence, symbol }: Point) {
  const [line, pool] = evidence.split("\n", 2);
  const match = /^强弱回放 · (\d{4}-\d{2}-\d{2}) · (单|3|5)日$/.exec(line);
  if (!match || !pool?.startsWith("观察池　")) return null;
  const day = match[1];
  const codes = pool.slice("观察池　".length).replaceAll("、", ",");
  if (!codes || !symbol) return null;
  const saved = parseReplay(new URLSearchParams({ pool: codes, day, focus: symbol, period: match[2] }));
  return saved && { day, symbols: saved.pool, selected: symbol, period: saved.period };
}

// Call only in the click handler. A different comparison set would invalidate the prediction.
export function score(context: Context, prediction: Prediction) {
  const { stocks, dates, selected, index, period } = context;
  const info = dayInfo(context);
  const next = dates[index + 1];
  if (!info || !next || !info.rank || info.count < 2) return null;
  const after = ranked(stocks, index + 1, period);
  const rank = after.find(r => r.stock.symbol === selected)?.rank;
  if (!rank || after.some(r => (r.rank == null) !== (changeAt(r.stock, index, period) == null))) return null;
  const actual = rank < info.rank ? "上升" : rank > info.rank ? "下降" : "不变";
  const verdict = prediction === actual ? "判断一致" : "判断不同";
  const detail = "判断次日名次" + prediction + "，" + shortDay(next) + " 实际" + actual + "。";
  const title = "回放练习 · " + info.stock.name + " · " + dates[index];
  const draft: ResearchNoteDraft = {
    symbol: selected, title, deadline: null, counter: "", evidence: info.evidence,
    thesis: detail + "第 " + info.rank + " 位 → 第 " + rank + " 位。",
  };
  return { draft, detail, verdict, before: info.rank, after: rank };
}
