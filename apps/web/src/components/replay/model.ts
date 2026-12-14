import type { ApiReplayBar, ApiReplayStock, ApiReplayWindow } from "@pgc-ai/api-contract";

export type ReplayBar = ApiReplayBar;
export type ReplayStock = ApiReplayStock;
export type ReplayWindow = ApiReplayWindow;
export type ReplayPeriod = 1 | 3 | 5;
export type ReplayMode = "rank" | "stock" | "duo";

export type ReplaySurfaceProps = ReplayWindow & {
  mode: ReplayMode;
  index: number;
  selected: string;
  peer: string;
  period: ReplayPeriod;
  span: 5 | 10 | 20;
  onSeek: (index: number) => void;
  onSelect: (symbol: string) => void;
  onCompare: (symbol: string) => void;
  onOpenStock?: () => void;
  averages?: boolean;
  marks?: boolean;
  playing?: boolean;
};

export type JournalButtonProps = {
  onPause: () => void;
  onRestore: (symbols: string[], day: string, selected: string, period: ReplayPeriod) => void;
};

export type ReplayJournalProps = Pick<ReplaySurfaceProps, "dates" | "stocks" | "index" | "selected" | "mode" | "period" | "onSeek"> & {
  practice: boolean;
  onStart: () => void;
  onReveal: () => void;
  onExit: () => void;
  onPause: () => void;
  onStock: () => void;
  onDuo: () => void;
};

// Use endpoints from the same market calendar. A missing close must not shift a stock's window.
export function changeAt(stock: ReplayStock, index: number, period: ReplayPeriod = 1) {
  const first = stock.bars[index - period]?.close;
  const last = stock.bars[index]?.close;
  if (!first || first <= 0 || !Number.isFinite(first) || !last || last <= 0 || !Number.isFinite(last)) return null;
  const result = (last / first - 1) * 100;
  return Number.isFinite(result) ? result : null;
}

type Ranking = { stock: ReplayStock; rank: number | null; change: number | null };

export function ranked(stocks: ReplayStock[], index: number, period: ReplayPeriod): Ranking[] {
  const list: Ranking[] = stocks.map(stock => ({ stock, change: changeAt(stock, index, period), rank: null }));
  list.sort((a, b) => {
    if (a.change === null || b.change === null) return Number(a.change === null) - Number(b.change === null);
    return b.change - a.change || a.stock.symbol.localeCompare(b.stock.symbol);
  });
  let previous: number | null = null;
  let rank = 0;
  for (const [position, item] of list.entries()) {
    if (item.change === null) break;
    if (previous === null || previous - item.change > 1e-8) {
      rank = position + 1;
      previous = item.change;
    }
    item.rank = rank;
  }
  return list;
}

export function breadth(stocks: ReplayStock[], index: number) {
  const result = { up: 0, down: 0, flat: 0, missing: 0 };
  for (const stock of stocks) {
    const n = changeAt(stock, index);
    result[n === null ? "missing" : n > 0 ? "up" : n < 0 ? "down" : "flat"]++;
  }
  return result;
}

export function timelineDays({ dates, stocks }: ReplayWindow, index: number) {
  return dates.map((day, i) => ({
    day,
    counts: i > 0 && i <= index ? breadth(stocks, i) : null,
  }));
}

export function practiceIndex(stocks: ReplayStock[], selected: string, index: number, period: ReplayPeriod) {
  const last = (stocks[0]?.bars.length ?? 0) - 1;
  const start = index === last ? Math.max(period, last - 9) : Math.max(index, period);
  // No look-ahead for direction. Require two comparable days with the same participants.
  for (let offset = 0; offset < last - period; offset++) {
    const day = (start - period + offset) % (last - period) + period;
    const valid = stocks.filter(stock => changeAt(stock, day, period) !== null);
    if (valid.length > 1 && valid.some(stock => stock.symbol === selected) &&
      stocks.every(stock => (changeAt(stock, day, period) === null) === (changeAt(stock, day + 1, period) === null))) return day;
  }
  return null;
}

export function replayHref(symbols: string[], day: string, selected: string, period: ReplayPeriod) {
  const params = new URLSearchParams({ pool: symbols.join(","), day, focus: selected, period: String(period) });
  return "/replay?" + params;
}

export function parseReplay(params: URLSearchParams) {
  const valid = (s: string) => /^\d{6}\.(SH|SZ|BJ)$/.test(s);
  const focus = params.get("focus") || params.get("symbol") || "";
  const pool = params.get("pool")?.split(",") ?? [];
  const day = params.get("day") || "";
  const period = Number(params.get("period"));
  const cutoff = params.get("cutoff");
  if (cutoff !== null && (cutoff !== "1" || !day)) return null;
  if (pool.length > 9 || pool.some(s => !valid(s)) || new Set(pool).size !== pool.length ||
      (focus && (!valid(focus) || (pool.length && !pool.includes(focus)))) ||
      (day && (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(Date.parse(day)) ||
        new Date(day).toISOString().slice(0, 10) !== day))) return null;
  return { pool, focus, day, ...(cutoff ? { cutoff: true } : {}), period: (period === 3 || period === 5 ? period : 1) as ReplayPeriod };
}
