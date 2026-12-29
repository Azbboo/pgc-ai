import type { DragonTigerSeatRow, DragonTigerSection, DragonTigerStockItem, SeatAuthGrade } from "@/types/terminal";
import type { CapitalCampsSection } from "@/types/review";

export const DEFAULT_DOSSIER_WINDOW_DAYS = 30;

export const structureEdge = {
  up: "!border-l-up", gold: "!border-l-gold", optic: "!border-l-optic",
  purple: "!border-l-purpleWarn", down: "!border-l-down",
};

export const gradeTone: Record<SeatAuthGrade, string> = {
  HIGH: "text-statusSuccess", SUSPECT: "text-statusDanger", MIXED_QUANT: "text-gold",
  SPOOF_RISK: "text-down", LASA: "text-down", NORMAL: "text-ink2",
};

export type CampFilterKey = "INST" | "NORTH" | "HOT_HIGH" | "QUANT" | "LASA";
export type LhbFlagKey = "three_day_add" | "resonance";
export type BoardCategory = "all" | "hotmoney" | "inst" | "quant" | "suspect" | "lasa";

export const CAMP_LABELS: Record<CampFilterKey, string> = {
  INST: "真机构",
  NORTH: "北向通道",
  HOT_HIGH: "高可信游资",
  QUANT: "量化·假机构",
  LASA: "拉萨散户",
};

export const FLAG_LABELS: Record<LhbFlagKey, string> = {
  three_day_add: "3日连加",
  resonance: "共振锁仓",
};

export function normalizeHotmoneySub(raw: string | null): "lhb" | "holdings" | "seats" {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "holdings") return "holdings";
  if (v === "seats") return "seats";
  return "lhb";
}

export function normalizeCampParam(raw: string | null): CampFilterKey | null {
  const v = (raw ?? "").trim().toUpperCase();
  if (v === "INST") return "INST";
  if (v === "NORTH") return "NORTH";
  if (v === "HOT_HIGH" || v === "HOTMONEY") return "HOT_HIGH";
  if (v === "QUANT" || v === "QUANT_FAKE") return "QUANT";
  if (v === "LASA") return "LASA";
  return null;
}

export function normalizeFlagParam(raw: string | null): LhbFlagKey | null {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "three_day_add" || v === "multi_day") return "three_day_add";
  if (v === "resonance" || v === "resonance_lock") return "resonance";
  return null;
}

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

function fmtWanAbs(value: number) {
  if (!Number.isFinite(value)) return "—";
  const amount = Math.abs(value);
  return amount >= 10000
    ? (amount / 10000).toFixed(2) + "亿"
    : amount.toLocaleString("zh-CN", { maximumFractionDigits: 0 }) + "万";
}

export function netYi(value: number) {
  return Number.isFinite(value) ? (value > 0 ? "+" : "") + value.toFixed(2) + "亿" : "—";
}

export function turnover(value: number) {
  return Number.isFinite(value) ? value.toFixed(1) + "%" : "—";
}

export function seatBalance(stock?: Partial<Pick<DragonTigerStockItem, "buy_seats" | "sell_seats">> | null) {
  const valid = (n: number) => Number.isFinite(n) && n > 0 ? n : 0;
  const buy = (stock?.buy_seats ?? []).slice(0, 5).reduce((sum, seat) => sum + valid(seat.buy_wan), 0);
  const sell = (stock?.sell_seats ?? []).slice(0, 5).reduce((sum, seat) => sum + valid(seat.sell_wan), 0);
  const total = buy + sell;
  return { buy, sell, net: buy - sell, buyPct: total > 0 && Number.isFinite(total) ? (buy / total) * 100 : 0 };
}

export function seatLeaderboardQueryKey(
  days: number,
  groupBy: "trader" | "branch",
  verifiedOnly: boolean,
  sortBy: string,
  search: string,
  limit: number
) {
  return ["review", "seats", days, groupBy, verifiedOnly, sortBy, search, limit] as const;
}

export function hasCampSeat(stock: DragonTigerStockItem, camp: CampFilterKey): boolean {
  if (!stock.has_seats) return false;
  const seats = [...(stock.buy_seats ?? []), ...(stock.sell_seats ?? [])];
  if (camp === "QUANT") {
    return (
      stock.quant_seat_count > 0 ||
      seats.some((s) => s.role_type === "QUANT" || s.auth_grade === "MIXED_QUANT")
    );
  }
  if (camp === "NORTH") {
    return seats.some((s) => s.role_type === "NORTH");
  }
  if (camp === "LASA") {
    return stock.lasa_seat_count > 0 || seats.some((s) => s.role_type === "LASA");
  }
  if (camp === "INST") {
    return seats.some((s) => s.role_type === "INST" && s.auth_grade === "HIGH");
  }
  // HOT_HIGH
  return (
    stock.high_conf_hot_count > 0 ||
    seats.some((s) => s.role_type === "HOT" && s.auth_grade === "HIGH")
  );
}

export function isQuantMixedStock(stock: DragonTigerStockItem): boolean {
  const tag = stock.structure_tag ?? "";
  if (tag.includes("量化") || tag.includes("混居")) return true;
  if (stock.category === "mixed" && (stock.quant_seat_count > 0 || hasCampSeat(stock, "QUANT"))) return true;
  if (stock.category === "suspect" && (stock.buy_seats ?? []).some((s) => s.auth_grade === "MIXED_QUANT")) return true;
  return false;
}

export function isRealMainStock(stock: DragonTigerStockItem): boolean {
  if (!stock.has_seats) return false;
  if (isQuantMixedStock(stock)) return false;
  if (stock.category === "lasa" || stock.structure_tag.includes("拉萨")) return false;
  if (stock.category === "suspect" || stock.structure_tag.includes("套壳") || stock.structure_tag.includes("蹭席")) {
    return false;
  }
  return (
    stock.high_conf_hot_count > 0 ||
    stock.inst_net_wan >= 1500 ||
    hasCampSeat(stock, "INST") ||
    hasCampSeat(stock, "HOT_HIGH") ||
    hasCampSeat(stock, "NORTH")
  );
}

export function matchesBoardCategory(stock: DragonTigerStockItem, category: BoardCategory): boolean {
  if (category === "all") return true;
  if (category === "quant") return isQuantMixedStock(stock);
  return stock.category === category;
}

export function buildFlagSets(capitalCamps?: CapitalCampsSection | null) {
  return {
    threeDayAdd: new Set((capitalCamps?.multi_day_accumulations ?? []).map((s) => s.symbol.toUpperCase())),
    resonance: new Set((capitalCamps?.resonance_locks ?? []).map((s) => s.symbol.toUpperCase())),
  };
}

export type SortField = "pct_chg" | "lhb_net_yi" | "turnover_rate";
export type BoardFilter = {
  category: BoardCategory | DragonTigerStockItem["category"];
  trader: string;
  query: string;
  sort: SortField;
  ascending: boolean;
  realMainOnly?: boolean;
  camp?: CampFilterKey | null;
  flag?: LhbFlagKey | null;
};

export function boardRows(
  data: Partial<DragonTigerSection> | null | undefined,
  filter: BoardFilter,
  flagSets?: { threeDayAdd: Set<string>; resonance: Set<string> }
) {
  const { trader, query, category, sort, ascending, realMainOnly, camp, flag } = filter;
  const traders = Array.isArray(data?.active_traders) ? data.active_traders : [];
  const listed = Array.isArray(data?.listed_stocks) ? data.listed_stocks : [];
  const symbols = new Set(traders.find((t) => t.name === trader)?.stocks?.map((s) => s.symbol) ?? []);
  const term = query.trim().toLowerCase();
  return listed.filter((stock) => {
    if (category !== "all") {
      if (category === "quant") {
        if (!isQuantMixedStock(stock)) return false;
      } else if (stock.category !== category) {
        return false;
      }
    }
    if (realMainOnly && !isRealMainStock(stock)) return false;
    if (camp && !hasCampSeat(stock, camp)) return false;
    if (flag) {
      const sym = stock.symbol.toUpperCase();
      if (flag === "three_day_add" && !flagSets?.threeDayAdd.has(sym)) return false;
      if (flag === "resonance" && !flagSets?.resonance.has(sym)) return false;
    }
    if (
      trader &&
      !symbols.has(stock.symbol) &&
      ![...(stock.buy_seats ?? []), ...(stock.sell_seats ?? [])].some((seat) => seat.trader_name === trader)
    ) {
      return false;
    }
    return !term || [stock.symbol, stock.code, stock.name, stock.industry, stock.reason, stock.structure_tag]
      .some((field) => field?.toLowerCase().includes(term));
  }).sort((a, b) => {
    if (!Number.isFinite(a[sort])) return Number.isFinite(b[sort]) ? 1 : 0;
    if (!Number.isFinite(b[sort])) return -1;
    return ascending ? a[sort] - b[sort] : b[sort] - a[sort];
  });
}

export function keySeats(stock: DragonTigerStockItem) {
  const tags = [...(stock.hot_money_tags ?? [])];
  if (Math.abs(stock.inst_net_wan) >= 1500) tags.push("机构 " + fmtWan(stock.inst_net_wan));
  if (stock.lasa_seat_count) tags.push("拉萨 ×" + stock.lasa_seat_count);
  return tags.slice(0, 2);
}

export function isSameSeatLabel(traderName: string, seatName: string): boolean {
  const a = (traderName || "").trim().replace(/\s+/g, "");
  const b = (seatName || "").trim().replace(/\s+/g, "");
  return Boolean(a && b && a === b);
}

export function formatSeatAuthReason(seat: DragonTigerSeatRow, buy: boolean): string {
  const raw = (seat.auth_reason || "").trim();
  if (buy) return raw;
  const hasBuyCopy = /单向动用|单向主买|主买可信/.test(raw);
  const mismatchedBuyDominant = seat.buy_wan > seat.sell_wan && seat.sell_wan > 0 && /净额\+/.test(raw);
  if (!hasBuyCopy && !mismatchedBuyDominant) return raw;
  const label = seat.trader_name || seat.seat_name || "该席位";
  if (seat.buy_wan > 0 && seat.sell_wan > 0) {
    return `${label}卖侧卖出${fmtWanAbs(seat.sell_wan)}（同日另买${fmtWanAbs(seat.buy_wan)}，净额${fmtWan(seat.net_wan)}），留意双向换手与高位兑现。`;
  }
  return `${label}卖侧净出货${fmtWanAbs(seat.sell_wan)}（净额${fmtWan(seat.net_wan)}），留意抛压承接。`;
}
