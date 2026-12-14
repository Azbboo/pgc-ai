import type { DragonTigerSection, DragonTigerStockItem, SeatAuthGrade } from "@/types/terminal";

export const structureEdge = {
  up: "!border-l-up", gold: "!border-l-gold", optic: "!border-l-optic",
  purple: "!border-l-purpleWarn", down: "!border-l-down",
};

export const gradeTone: Record<SeatAuthGrade, string> = {
  HIGH: "text-statusSuccess", SUSPECT: "text-statusDanger", MIXED_QUANT: "text-gold",
  SPOOF_RISK: "text-down", LASA: "text-down", NORMAL: "text-ink2",
};

export function direction(value: number) {
  return Number.isFinite(value) && value !== 0 ? (value > 0 ? "text-up" : "text-down") : "text-ink2";
}

export function fmtWan(value: number) {
  if (!Number.isFinite(value)) return "—";
  const amount = Math.abs(value);
  const sign = value > 0 ? "+" : value < 0 ? "-" : "";
  return sign + (amount >= 10000
    ? (amount / 10000).toFixed(2) + "亿"
    : amount.toLocaleString("zh-CN", { maximumFractionDigits: 0 }) + "万");
}

export function netYi(value: number) {
  return Number.isFinite(value) ? (value > 0 ? "+" : "") + value.toFixed(2) + "亿" : "—";
}

export function turnover(value: number) {
  return Number.isFinite(value) ? value.toFixed(1) + "%" : "—";
}

export function seatBalance(stock: Pick<DragonTigerStockItem, "buy_seats" | "sell_seats">) {
  const valid = (n: number) => Number.isFinite(n) && n > 0 ? n : 0;
  const buy = stock.buy_seats.slice(0, 5).reduce((sum, seat) => sum + valid(seat.buy_wan), 0);
  const sell = stock.sell_seats.slice(0, 5).reduce((sum, seat) => sum + valid(seat.sell_wan), 0);
  const total = buy + sell;
  return { buy, sell, net: buy - sell, buyPct: total > 0 && Number.isFinite(total) ? (buy / total) * 100 : 0 };
}

export type SortField = "pct_chg" | "lhb_net_yi" | "turnover_rate";
export type BoardFilter = {
  category: "all" | DragonTigerStockItem["category"];
  trader: string;
  query: string;
  sort: SortField;
  ascending: boolean;
};

export function boardRows(data: DragonTigerSection, filter: BoardFilter) {
  const { trader, query, category, sort, ascending } = filter;
  const symbols = new Set(data.active_traders.find((t) => t.name === trader)?.stocks.map((s) => s.symbol));
  const term = query.trim().toLowerCase();
  return data.listed_stocks.filter((stock) => {
    if (category !== "all" && stock.category !== category) return false;
    if (trader && !symbols.has(stock.symbol) &&
        ![...stock.buy_seats, ...stock.sell_seats].some((seat) => seat.trader_name === trader)) return false;
    return !term || [stock.symbol, stock.code, stock.name, stock.industry, stock.reason, stock.structure_tag]
      .some((field) => field?.toLowerCase().includes(term));
  }).sort((a, b) => {
    if (!Number.isFinite(a[sort])) return Number.isFinite(b[sort]) ? 1 : 0;
    if (!Number.isFinite(b[sort])) return -1;
    return ascending ? a[sort] - b[sort] : b[sort] - a[sort];
  });
}

export function keySeats(stock: DragonTigerStockItem) {
  const tags = [...stock.hot_money_tags];
  if (Math.abs(stock.inst_net_wan) >= 1500) tags.push("机构 " + fmtWan(stock.inst_net_wan));
  if (stock.lasa_seat_count) tags.push("拉萨 ×" + stock.lasa_seat_count);
  return tags.slice(0, 2);
}
