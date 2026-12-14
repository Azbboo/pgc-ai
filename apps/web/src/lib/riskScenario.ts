import { activePoolItem, poolLevels } from "./researchPoolLevels";
import type { ResearchPoolItem } from "@/types/screener";

export type Lines = { trig: number; stop: number; target: number };
export type Budget = { capitalWan: number; riskPct: number };

const finitePositive = (v: number) => Number.isFinite(v) && v > 0;
const cents = (v: number) => Math.round(v * 100);
const round = (v: number) => cents(v) / 100;

export function validBasis({ trig, stop, target }: Lines) {
  return (
    [trig, stop, target].every((n) => finitePositive(n) && n <= 999999 && Math.abs(round(n) - n) < 1e-8) &&
    cents(stop) < cents(trig) &&
    cents(trig) < cents(target)
  );
}

export function payoff(lines: Lines) {
  if (!validBasis(lines)) return null;
  const risk = cents(lines.trig) - cents(lines.stop);
  const reward = cents(lines.target) - cents(lines.trig);
  return {
    risk,
    reward,
    ratio: reward / risk,
    lossPct: (100 * risk) / cents(lines.trig),
    gainPct: (100 * reward) / cents(lines.trig),
  };
}

/** Price and budget arithmetic in integer fen. This is an editable estimate, not an order. */
export function sizeScenario(lines: Lines, { capitalWan, riskPct }: Budget) {
  const delta = payoff(lines);
  if (!delta || !finitePositive(capitalWan) || !finitePositive(riskPct) || riskPct > 100 || capitalWan > 1e6)
    return null;
  const capital = Math.round(capitalWan * 1e6);
  if (!capital) return null;
  const budget = Math.floor((capital * riskPct) / 100 + 1e-6);
  const byRisk = Math.floor(budget / delta.risk);
  const byCash = Math.floor(capital / cents(lines.trig));
  const shares = 100 * Math.floor(Math.min(byCash, byRisk) / 100);
  const cost = shares * cents(lines.trig);
  return {
    ...delta,
    shares,
    cost: cost / 100,
    weight: (100 * cost) / capital,
    limit: budget / 100,
    loss: (delta.risk * shares) / 100,
    profit: (delta.reward * shares) / 100,
  };
}

export function defaultScenario(pool: ResearchPoolItem | undefined, price: number) {
  const levels = poolLevels(pool);
  if (levels && pool && activePoolItem(pool)) return { ...levels, pinned: false };
  const p = finitePositive(price) ? price : 0;
  return { trig: round(p), stop: round(p * 0.94), target: round(p * 1.15), pinned: false, poolId: null };
}

type Weighted = { slot_idx: number; symbol: string; planned_pct?: number };

/** Alternative plans can coexist. Show the effect of replacing this slot without inferring actual holdings. */
export function compareScenario(weight: number, limit: number | undefined, slots: Weighted[], index: number) {
  const total = slots.reduce((sum, slot) => {
    const pct = slot.planned_pct;
    return slot.slot_idx !== index && slot.symbol && pct != null && finitePositive(pct) ? sum + pct : sum;
  }, weight);
  const checked = limit != null && Number.isFinite(limit) && limit >= 0 && limit <= 100;
  const personal = !checked
    ? "单只仓位上限暂时无法核对"
    : weight > limit + 1e-8
      ? "超过参谋设置的单只上限 " + limit + "%"
      : "";
  const combined =
    total > 100 + 1e-8 ? "若同时执行，五格计划合计 " + formatWeight(total) + "，超过 100%" : "";
  return { total, warning: [personal, combined].filter(Boolean).join("。") };
}

export function formatWeight(weight: number) {
  if (!Number.isFinite(weight) || weight < 0) return "—";
  return weight > 0 && weight < 0.05 ? "<0.1%" : weight.toFixed(1) + "%";
}
