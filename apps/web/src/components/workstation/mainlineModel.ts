import { fmtPct } from "@/lib/formatters";
import type { SectorResonanceItem as Sector, SectorCoreLeader } from "@/lib/sectorResonanceApi";
import type { MainlineFocus } from "@/stores/mainline";
import type { Journal, Plan, Position } from "@/components/trade/journal";
import type { LiveTick } from "@/types/core";

export type LineStock = { symbol: string; name: string };
export type PersonalMatch = {
  positions: Position[];
  plans: Plan[];
  costPct: number | null;
  books: Map<string, string[]>;
};

export function exposure(symbols: string[] | undefined, journal?: Journal): PersonalMatch | undefined {
  if (!symbols || !journal || journal.account !== "actual") return;
  const members = new Set(symbols);
  const positions = journal.positions.filter((p) => members.has(p.symbol));
  const plans = journal.plans.filter((p) => members.has(p.symbol));
  const cost = positions.reduce((sum, p) => sum + p.cost, 0);
  const share = journal.cost > 0 ? (cost / journal.cost) * 100 : null;
  const active = new Map<string, Map<string, number>>();
  for (const f of journal.fills) {
    if (!members.has(f.symbol)) continue;
    const book = f.book_id || "main";
    const byBook = active.get(f.symbol) ?? new Map<string, number>();
    byBook.set(book, (byBook.get(book) ?? 0) + (f.side === "buy" ? f.quantity : -f.quantity));
    active.set(f.symbol, byBook);
  }
  const books = new Map<string, string[]>();
  for (const [symbol, entries] of active) {
    books.set(
      symbol,
      [...entries].filter(([, q]) => q > 0).map(([id]) => id)
    );
  }
  for (const stock of positions) if (stock.book_ids) books.set(stock.symbol, stock.book_ids);
  return { positions, plans, costPct: share != null && Number.isFinite(share) ? share : null, books };
}

export function eligibleLeaders(sector: Sector, symbols?: string[]) {
  const members = symbols && new Set(symbols);
  return (sector.core_leaders ?? []).filter(
    (stock) =>
      (!members || members.has(stock.symbol)) &&
      /^\d{6}\.(SH|SZ|BJ)$/.test(stock.symbol) &&
      Number.isFinite(stock.price) &&
      stock.price > 0 &&
      Number.isFinite(stock.pct_chg)
  );
}

export function follow(sector: Sector, member: LineStock): MainlineFocus {
  return {
    name: sector.sector_name,
    code: sector.sector_code,
    level: sector.level,
    day: sector.trade_date,
    memberDay: sector.member_date ?? null,
    members: sector.member_total ?? sector.member_count,
    covered: sector.member_count,
    avg: sector.avg_pct,
    red: sector.red_ratio_pct,
    phase: sector.phase || sector.lifecycle_label,
    symbol: member.symbol,
    stock: member.name,
  };
}

export function selectLead(sector: Sector, members: string[] | undefined, current: string) {
  const leaders = eligibleLeaders(sector, members);
  const primary = leaders.find((item) => item.symbol === current) ?? leaders[0];
  return primary ? follow(sector, primary) : null;
}

/** Keep the previous slots during polling. New arrivals fill vacancies first. */
export function stableSectors(rows: Sector[], slots: string[]) {
  if (!slots.length) return rows;
  const current = new Map(rows.map((row) => [row.sector_code, row]));
  const seen = new Set(slots);
  const arrivals = rows.filter((row) => !seen.has(row.sector_code));
  const result: Sector[] = [];
  for (const code of slots) {
    const row = current.get(code) ?? arrivals.shift();
    if (row) result.push(row);
  }
  return result.concat(arrivals);
}

export function lineQuote(stock: SectorCoreLeader, day: string, today: string, tick?: LiveTick) {
  const active =
    day === today &&
    tick?.trade_date === day &&
    !tick.is_snapshot &&
    tick.symbol === stock.symbol &&
    Number.isFinite(tick.price) &&
    tick.price > 0 &&
    Number.isFinite(tick.pct_chg);
  return active
    ? { price: tick.price, change: tick.pct_chg, tick: true }
    : { price: stock.price, change: stock.pct_chg, tick: false };
}

export function mainlineQuestion(f: MainlineFocus) {
  const basis = f.memberDay ? "成分日期 " + f.memberDay : "按现有行业名录归类";
  return (
    f.day +
    " 的" +
    f.name +
    "板块快照显示，红盘占比 " +
    fmtPct(f.red, 1, false) +
    "，平均涨跌 " +
    fmtPct(f.avg) +
    "（" +
    basis +
    "）。请核对" +
    f.stock +
    "与板块的强弱差异、持续性及可能推翻这一判断的证据。分清上述日期和最新行情，缺少材料请注明。"
  );
}

export function lineResearch(f: MainlineFocus) {
  const params = new URLSearchParams({
    source: "theme",
    day: f.day,
    observed: f.day,
    symbol: f.symbol,
    sector: f.code,
    level: f.level,
    reason: f.name + " · " + f.phase + " · 红盘 " + fmtPct(f.red, 1, false),
  });
  return "/research?" + params;
}

export function positionLink(symbol: string, book?: string) {
  const params = new URLSearchParams({ tab: "positions", focusStock: symbol });
  if (book) params.set("book", book);
  return "/trade?" + params;
}
