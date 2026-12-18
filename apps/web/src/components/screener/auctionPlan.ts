import type { ApiOpeningBook } from "@pgc-ai/api-contract";
import { cnSession } from "@/lib/domesticSession";
import type { PositionSlot, ResearchPoolItem } from "@/types/terminal";

export type PlanGroup = "both" | "included" | "outside";

export function shanghaiDay(now = Date.now()) {
  return new Date(now + 8 * 3600_000).toISOString().slice(0, 10);
}

export function canComparePlans(tradeDate: string, historical: boolean, hidden: boolean, now = Date.now()) {
  return !historical && !hidden && tradeDate === shanghaiDay(now);
}

export function activePlanSymbols(
  pool: Pick<ResearchPoolItem, "symbol" | "lifecycle_stage" | "plan_status">[],
  slots: Pick<PositionSlot, "symbol">[]
) {
  const active = pool.filter(
    (p) =>
      !["ELIMINATED", "EXITED"].includes(p.lifecycle_stage ?? "") &&
      !["AI_PENDING", "AI_ARCHIVED"].includes(p.plan_status ?? "")
  );
  return new Set([...active, ...slots].map((p) => p.symbol?.trim().toUpperCase()).filter(Boolean));
}

export function partitionCandidates<T extends { symbol: string }>(
  candidates: T[],
  plan: Set<string>,
  group: PlanGroup
) {
  const included: T[] = [],
    outside: T[] = [];
  for (const item of candidates) (plan.has(item.symbol.toUpperCase()) ? included : outside).push(item);
  return {
    rows: group === "both" ? candidates : group === "included" ? included : outside,
    included: included.length,
    outside: outside.length,
  };
}

export function planSymbols(book: ApiOpeningBook | null) {
  if (!book || book.phase === "unknown" || book.phase === "closed") return null;
  return new Set(book.items.map((row) => row.symbol.toUpperCase()));
}

export function openingRefresh(date: string, now: Date): number | false {
  const { day, state, minute } = cnSession(now);
  if (date !== day || state !== "trading" || minute >= 575) return false;
  return minute >= 554 ? 15_000 : 60_000;
}

export function auctionCloseAt(now: Date) {
  const { state, day } = cnSession(now);
  return state === "trading" ? Date.parse(day + "T15:05:00+08:00") : null;
}

export function auctionRefresh(now: Date) {
  const { state, minute } = cnSession(now);
  if (state !== "trading" || minute < 554 || minute >= 905 || (minute >= 691 && minute < 779)) return 60_000;
  return minute < 570 ? 10_000 : minute < 575 ? 15_000 : 30_000;
}
