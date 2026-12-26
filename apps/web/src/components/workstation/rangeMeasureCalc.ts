import { observedAmount } from "@/lib/klineHelpers";
import type { KlinePeriod, UniversalKlineBar } from "@/types/terminal";

export interface RangeMeasureResult {
  startIndex: number;
  endIndex: number;
  startIso: string;
  endIso: string;
  barCount: number;
  barCountLabel: string;
  startClose: number;
  endClose: number;
  deltaPrice: number | null;
  deltaPct: number | null;
  highestHigh: number;
  lowestLow: number;
  amplitudePct: number | null;
  maxDrawdownPct: number;
  totalTurnoverYi: number | null;
  knownTurnoverBars: number;
  partialTurnover: boolean;
}

function formatBarCountLabel(count: number, period: KlinePeriod): string {
  if (period === "week") return `${count} 根周线`;
  if (period === "month") return `${count} 根月线`;
  return `${count} 交易日`;
}

/**
 * Compute deterministic range measurement metrics between two bar indices.
 * Strictly causal close-to-close peak-to-trough max drawdown (<= 0%) and honest turnover aggregation.
 */
export function computeRangeMeasure(
  bars: readonly UniversalKlineBar[],
  anchorIndex: number,
  targetIndex: number,
  period: KlinePeriod = "day"
): RangeMeasureResult | null {
  if (!Array.isArray(bars) || bars.length === 0) return null;
  if (!Number.isFinite(anchorIndex) || !Number.isFinite(targetIndex)) return null;

  const clampedA = Math.max(0, Math.min(bars.length - 1, Math.round(anchorIndex)));
  const clampedB = Math.max(0, Math.min(bars.length - 1, Math.round(targetIndex)));
  const startIndex = Math.min(clampedA, clampedB);
  const endIndex = Math.max(clampedA, clampedB);

  const startBar = bars[startIndex];
  const endBar = bars[endIndex];
  if (!startBar || !endBar) return null;

  const barCount = endIndex - startIndex + 1;
  const startClose = startBar.c;
  const endClose = endBar.c;
  const hasCloses = Number.isFinite(startClose) && Number.isFinite(endClose);
  const deltaPrice = hasCloses ? endClose - startClose : null;
  const deltaPct = hasCloses && startClose > 0 ? ((endClose - startClose) / startClose) * 100 : null;

  let highestHigh = -Infinity;
  let lowestLow = Infinity;
  let runningPeak = 0;
  let maxDrawdownPct = 0;
  let turnoverSum = 0;
  let knownTurnoverBars = 0;

  for (let i = startIndex; i <= endIndex; i++) {
    const b = bars[i];
    if (!b) continue;
    if (Number.isFinite(b.h) && b.h > highestHigh) highestHigh = b.h;
    if (Number.isFinite(b.l) && b.l > 0 && b.l < lowestLow) lowestLow = b.l;

    if (Number.isFinite(b.c) && b.c > 0) {
      if (runningPeak <= 0 || b.c > runningPeak) {
        runningPeak = b.c;
      } else {
        const dd = ((b.c - runningPeak) / runningPeak) * 100;
        if (Number.isFinite(dd) && dd < maxDrawdownPct) {
          maxDrawdownPct = dd;
        }
      }
    }

    const amt = observedAmount(b);
    if (amt !== undefined) {
      turnoverSum += amt;
      knownTurnoverBars += 1;
    }
  }

  if (!Number.isFinite(highestHigh) || !Number.isFinite(lowestLow)) return null;

  const amplitudePct = lowestLow > 0 ? ((highestHigh - lowestLow) / lowestLow) * 100 : null;
  const totalTurnoverYi = knownTurnoverBars > 0 ? turnoverSum : null;

  return {
    startIndex,
    endIndex,
    startIso: startBar.iso,
    endIso: endBar.iso,
    barCount,
    barCountLabel: formatBarCountLabel(barCount, period),
    startClose,
    endClose,
    deltaPrice,
    deltaPct,
    highestHigh,
    lowestLow,
    amplitudePct,
    maxDrawdownPct: Math.min(0, maxDrawdownPct),
    totalTurnoverYi,
    knownTurnoverBars,
    partialTurnover: knownTurnoverBars > 0 && knownTurnoverBars < barCount,
  };
}
