import { proposal, type Terms } from "@/components/trade/planModel";
import { poolLevels } from "@/lib/researchPoolLevels";
import type { ResearchPoolItem } from "@/types/screener";
import type { UniversalKlineBar } from "@/types/terminal";

export type TacticalSource = "plan" | "pool" | "position" | "draft";
export type TacticalLevels = { low?: number; high?: number; stop?: number; target?: number; cost?: number };
export type TacticalDraft = Required<Omit<TacticalLevels, "cost">>;
export type TacticalSeed = TacticalDraft & { id: number; symbol: string; sourceLabel: string };
export type TacticalSpec = {
  source: TacticalSource;
  sourceLabel: string;
  levels: TacticalLevels;
  livePrice: number | null;
  planId?: string;
};
export type TacticalMetrics = {
  valid: boolean;
  entryAnchor: number | null;
  rr: number | null;
  rewardPct: number | null;
  riskPct: number | null;
  distPct: number | null;
  inEntryZone: boolean;
  rrGrade: "high" | "mid" | "low" | "none";
};

export function positivePrice(n?: number | null): n is number {
  return typeof n === "number" && Number.isFinite(n) && n > 0;
}

export function validTacticalDraft(d: Partial<TacticalDraft>): d is TacticalDraft {
  const { low, high, stop, target } = d;
  return positivePrice(stop) && positivePrice(low) && positivePrice(high) && positivePrice(target) &&
    stop < low && low <= high && high < target && target <= 999999;
}

export function roundedTacticalDraft(d: Partial<TacticalDraft>): TacticalDraft | null {
  if (!validTacticalDraft(d)) return null;
  const round = (n: number) => Math.round(n * 100) / 100;
  const result = { low: round(d.low), high: round(d.high), stop: round(d.stop), target: round(d.target) };
  return validTacticalDraft(result) ? result : null;
}

export function buildAnchorTactical(anchorPrice: number): TacticalDraft | null {
  if (!positivePrice(anchorPrice) || anchorPrice > 999999) return null;
  const high = Math.round((anchorPrice + Number.EPSILON * anchorPrice) * 100);
  const low = Math.round(high * 985 / 1000);
  const stop = Math.round(high * 94 / 100);
  const target = Math.round(high * 115 / 100);
  if (stop < 1 || stop >= low || low > high || high >= target || target > 99999900) return null;
  return { low: low / 100, high: high / 100, stop: stop / 100, target: target / 100 };
}

function finite(n: number) {
  return Number.isFinite(n) ? n : null;
}

export function computeTacticalMetrics({ levels, livePrice }: TacticalSpec): TacticalMetrics {
  const { low, high, stop, target, cost } = levels;
  const bounds = positivePrice(low) && positivePrice(high);
  const entryAnchor =
    bounds && low <= high ? low + (high - low) / 2 : ([high, low, cost].find(positivePrice) ?? null);
  const inEntryZone = bounds && positivePrice(livePrice) && livePrice >= low && livePrice <= high;
  const distPct =
    entryAnchor && positivePrice(livePrice) ? finite(((livePrice - entryAnchor) / entryAnchor) * 100) : null;
  const rewardPct =
    entryAnchor && positivePrice(target) && target > entryAnchor
      ? finite(((target - entryAnchor) / entryAnchor) * 100)
      : null;
  const riskPct =
    entryAnchor && positivePrice(stop) && stop < entryAnchor
      ? finite(((entryAnchor - stop) / entryAnchor) * 100)
      : null;
  const rr = rewardPct !== null && riskPct !== null && riskPct > 0.0001 ? finite(rewardPct / riskPct) : null;
  return {
    valid: entryAnchor !== null && (!bounds || low <= high),
    entryAnchor,
    inEntryZone,
    distPct,
    rewardPct,
    riskPct,
    rr,
    rrGrade: rr === null ? "none" : rr >= 2 ? "high" : rr >= 1.2 ? "mid" : "low",
  };
}

export function tacticalPoolLevels(item?: ResearchPoolItem): TacticalDraft | null {
  const row = poolLevels(item);
  if (!row?.canTrack) return null;
  return { low: row.low, high: row.trig, stop: row.stop, target: row.target };
}

export function buildDraftTactical(
  bars: UniversalKlineBar[],
  livePrice: number | null,
  poolPlan?: ResearchPoolItem,
): TacticalDraft | null {
  const pool = tacticalPoolLevels(poolPlan);
  if (pool) return pool;
  const anchor = positivePrice(livePrice) ? livePrice : bars.at(-1)?.c;
  if (!positivePrice(anchor)) return null;
  const minL = bars.length ? Math.min(...bars.slice(-10).map((bar) => bar.l)) : 0;
  const swing = positivePrice(minL) && minL < anchor * 0.985 && minL >= anchor * 0.88;
  // Work in whole cents to preserve strict separation even for penny stocks.
  const cents = (p: number) => Math.round((p + Number.EPSILON * p) * 100);
  const high = cents(anchor);
  const low = Math.min(high, cents(anchor * 0.99));
  const stop = Math.min(low - 1, cents(swing ? minL : anchor * 0.94));
  const target = Math.max(high + 1, cents(anchor * 1.15));
  if (stop < 1 || target > 99999900) return null;
  return { low: low / 100, high: high / 100, stop: stop / 100, target: target / 100 };
}

export function applyDragToLevels(levels: TacticalDraft, id: string, price: number): TacticalDraft;
export function applyDragToLevels(levels: TacticalLevels, id: string, price: number): TacticalLevels;
export function applyDragToLevels(levels: TacticalLevels, id: string, price: number): TacticalLevels {
  if (!positivePrice(price)) return levels;
  if (id === "entry" || (id === "high" && levels.low === levels.high && positivePrice(levels.high))) {
    return { ...levels, low: price, high: price };
  }
  if (id !== "low" && id !== "high" && id !== "target" && id !== "stop") return levels;
  return { ...levels, [id]: price };
}

export function projectBandRects(
  { low, high, cost, target, stop }: TacticalLevels,
  project: (price: number) => number | null,
  height: number,
) {
  function rect(upper?: number, lower?: number, entry = false) {
    if (
      !positivePrice(upper) ||
      !positivePrice(lower) ||
      upper <= lower ||
      !Number.isFinite(height) ||
      height < 2
    )
      return null;
    const a = project(upper),
      b = project(lower);
    if (a === null || b === null || !Number.isFinite(a) || !Number.isFinite(b)) return null;
    const start = Math.min(a, b),
      end = Math.max(a, b);
    const top = Math.max(0, start),
      bottom = Math.min(height, end);
    if (entry && start >= 0 && end <= height && bottom - top < 3) {
      const size = Math.min(3, height);
      return { top: Math.max(0, Math.min(height - size, (top + bottom - size) / 2)), height: size };
    }
    return bottom - top >= 2 ? { top, height: bottom - top } : null;
  }
  return {
    profitBand: rect(target, high ?? low ?? cost),
    entryBand: rect(high, low, true),
    stopBand: rect(low ?? high ?? cost, stop),
  };
}

export function draftToPlanTerms(symbol: string, { low, high, stop, target }: TacticalDraft): Terms {
  const terms = proposal(symbol);
  return { ...terms, scenarios: [{ ...terms.scenarios[0], low, high, stop, target }] };
}
