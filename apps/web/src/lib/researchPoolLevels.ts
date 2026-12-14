import type { ResearchPoolItem } from "@/types/screener";

type Measured = ResearchPoolItem & {
  ai_summary: { price: number };
  strike_low: number;
  strike_high: number;
  stop_price: number;
  target_price: number;
};

export function isPersonalObservation(item: Pick<ResearchPoolItem, "plan_status">) {
  return item.plan_status !== "AI_PENDING" && item.plan_status !== "AI_ARCHIVED";
}

export function hasPoolLevels(item?: ResearchPoolItem): item is Measured {
  return (
    !!item &&
    isPersonalObservation(item) &&
    item.ai_grade !== "PENDING" &&
    [item.ai_summary.price, item.strike_low, item.strike_high, item.stop_price, item.target_price].every(
      (n) => typeof n === "number" && Number.isFinite(n) && n > 0
    )
  );
}

const positive = (value: number | null | undefined): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;

export function activePoolItem(item: ResearchPoolItem) {
  return (
    isPersonalObservation(item) &&
    !["EXITED", "ELIMINATED"].includes(item.lifecycle_stage ?? "") &&
    !["ARCHIVED", "CANCELLED"].includes(item.plan_status ?? "")
  );
}

/** The upper boundary is the price at which an observation alert first enters the band.
 * Use the same defense and first objective as the member journal's pool plan. */
export function levelConflict(
  low?: number | null,
  high?: number | null,
  stop?: number | null,
  target?: number | null
) {
  if (!positive(low) || !positive(high)) return "";
  if (low > high) return "观察区间的下沿高于上沿";
  if (positive(stop) && stop >= low) return "防守价已达到或超过观察区下沿";
  if (positive(target) && target <= high) return "目标价未高于观察区上沿";
  return "";
}

export function poolLevels(item?: ResearchPoolItem) {
  if (!hasPoolLevels(item) || item.strike_low > item.strike_high) return null;
  const trig = item.strike_high;
  const stop = positive(item.trailing_stop) ? item.trailing_stop : item.stop_price;
  const target = positive(item.tp1_price) ? item.tp1_price : item.target_price;
  const conflict = levelConflict(item.strike_low, trig, stop, target);
  return {
    trig,
    low: item.strike_low,
    stop,
    target,
    symbol: item.symbol,
    poolId: item.pool_id,
    conflict,
    canTrack: activePoolItem(item) && !conflict,
  };
}
