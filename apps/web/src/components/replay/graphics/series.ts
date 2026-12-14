import type { ReplayBar, ReplayStock } from "../model";

const positive = (n?: number | null): n is number => n != null && Number.isFinite(n) && n > 0;

function validDate(date: string, previous?: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || (previous && date <= previous)) return false;
  const stamp = Date.parse(date);
  return Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0, 10) === date;
}

function ohlc(bar?: ReplayBar | null) {
  if (!bar) return null;
  const { open, high, low, close } = bar;
  if (!positive(open) || !positive(high) || !positive(low) || !positive(close)) return null;
  if (low > Math.min(open, close) || high < Math.max(open, close)) return null;
  return { open, high, low, close };
}

function mean(stock: ReplayStock, index: number, count: number) {
  if (index + 1 < count) return null;
  let sum = 0;
  for (let day = index + 1 - count; day <= index; day++) {
    const close = stock.bars[day]?.close;
    if (!positive(close)) return null;
    sum += close;
  }
  return Number.isFinite(sum) ? sum / count : null;
}

export type DailyRow = {
  close?: number;
  referenceRatio?: number | null;
  eventMark?: { label: string; personal: boolean; selected: boolean };
  time: string;
  index: number;
  candle: ReturnType<typeof ohlc>;
  amount: number | null;
  ma5: number | null;
  ma10: number | null;
};

/** Keep a whitespace row for missing observations so clicking never shifts to a different day. */
export function dailyRows(stock: ReplayStock, dates: string[], end: number): DailyRow[] {
  const rows: DailyRow[] = [];
  for (let index = 0; index <= end; index++) {
    const time = dates[index];
    if (!validDate(time, dates[index - 1])) return [];
    const bar = stock.bars[index];
    const amount = bar?.amount_yi;
    rows.push({
      time,
      index,
      candle: ohlc(bar),
      ...(bar && positive(bar.close) ? { close: bar.close, referenceRatio: bar.reference_ratio } : {}),
      amount: amount != null && Number.isFinite(amount) && amount >= 0 ? amount : null,
      ma5: mean(stock, index, 5),
      ma10: mean(stock, index, 10),
    });
  }
  return rows;
}

// Lightweight Charts joins separated line values across whitespace. Use one series per run.
export function continuousMeans(rows: DailyRow[], key: "ma5" | "ma10") {
  const runs: { time: string; value: number }[][] = [];
  let current: { time: string; value: number }[] = [];
  for (const row of rows) {
    const value = row[key];
    if (value == null) {
      current = [];
      continue;
    }
    if (!current.length) runs.push(current);
    current.push({ time: row.time, value });
  }
  return runs;
}

export type RelativePoint = { value: number; worst: number; close: number };
export type ComparisonRow = { index: number; time: string; pair: [RelativePoint, RelativePoint] };

function relative(stock: ReplayStock, start: number) {
  const base = stock.bars[start]?.close;
  let peak = 0;
  let worst = 0;
  return (index: number): RelativePoint | null => {
    const close = stock.bars[index]?.close;
    if (!positive(base) || !positive(close)) return null;
    peak = Math.max(peak, close);
    worst = Math.min(worst, (close / peak - 1) * 100);
    const value = (close / base - 1) * 100;
    return Number.isFinite(value) ? { close, worst, value } : null;
  };
}

/** The baseline and every intermediate trading day must be shared by both stocks. */
export function comparisonRows(
  first: ReplayStock,
  second: ReplayStock,
  dates: string[],
  end: number,
  span: 5 | 10 | 20
) {
  const start = Math.max(0, end - span);
  const rows: ComparisonRow[] = [];
  if (first.symbol === second.symbol || end <= start) return rows;
  const firstAt = relative(first, start);
  const secondAt = relative(second, start);
  for (let index = start; index <= end; index++) {
    const time = dates[index];
    if (!validDate(time, dates[index - 1])) return [];
    const a = firstAt(index),
      b = secondAt(index);
    if (!a || !b) return [];
    rows.push({ time, index, pair: [a, b] });
  }
  return rows;
}

export function price(n?: number | null) {
  return n != null && Number.isFinite(n) ? n.toFixed(2) : "—";
}

export function percent(n: number | null, digits = 2) {
  if (n == null || !Number.isFinite(n)) return "—";
  const rounded = Number(n.toFixed(digits));
  return (rounded > 0 ? "+" : "") + rounded.toFixed(digits) + "%";
}

export function ink(n: number | null) {
  if (n == null || !Number.isFinite(n) || Math.abs(n) < 0.005) return "var(--replay-muted)";
  return n > 0 ? "var(--up)" : "var(--down)";
}

export const shortDate = (time: string) => time.slice(5, 10).replace("-", "/");
