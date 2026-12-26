import type { UniversalKlineBar } from "@/types/terminal";

export interface VpvrVisibleRange {
  from: number;
  to: number;
}

export interface VpvrBin {
  index: number;
  low: number;
  high: number;
  mid: number;
  weight: number;
  share: number;
  isPoc: boolean;
  inValueArea: boolean;
  zone: "profit" | "trapped" | "split";
}

export interface VpvrResult {
  bins: VpvrBin[];
  minLow: number;
  maxHigh: number;
  pocIndex: number;
  pocPrice: number;
  pocShare: number;
  valPrice: number;
  vahPrice: number;
  avgCost: number;
  referencePrice: number;
  isHistoricalWindow: boolean;
  profitRatioPct: number;
  totalWeight: number;
  weightMode: "turnover" | "equal";
  barCount: number;
  fromIndex: number;
  toIndex: number;
}

const DEFAULT_FALLBACK_BARS = 60;
const VALUE_AREA_RATIO = 0.7;

function clampVisibleWindow(total: number, visibleRange: VpvrVisibleRange | null) {
  if (!visibleRange || !Number.isFinite(visibleRange.from) || !Number.isFinite(visibleRange.to)) {
    return { fromIndex: Math.max(0, total - DEFAULT_FALLBACK_BARS), toIndex: total - 1 };
  }
  const lo = Math.min(visibleRange.from, visibleRange.to);
  const hi = Math.max(visibleRange.from, visibleRange.to);
  let fromIndex = Math.max(0, Math.min(total - 1, Math.ceil(lo)));
  let toIndex = Math.max(0, Math.min(total - 1, Math.floor(hi)));
  if (toIndex < fromIndex) {
    const mid = Math.max(0, Math.min(total - 1, Math.round((lo + hi) / 2)));
    fromIndex = mid;
    toIndex = mid;
  }
  return { fromIndex, toIndex };
}

function hasKnownPositiveTurnover(bar: UniversalKlineBar): boolean {
  return (
    bar.hasTrades !== false &&
    bar.turnoverKnown !== false &&
    Number.isFinite(bar.turnoverYi) &&
    bar.turnoverYi > 0
  );
}

/**
 * Compute dynamic Visible-Range Volume Profile (VPVR) strictly from visible bars.
 * Reference price is always the last visible bar close (zero future-price leakage).
 * If any traded bar in the visible slice lacks known positive turnover, downgrades
 * honestly to equal weighting across all traded visible bars (`weightMode: "equal"`).
 */
export function computeVisibleVpvr(
  bars: readonly UniversalKlineBar[],
  visibleRange: VpvrVisibleRange | null,
  _currentPrice?: number | null,
  binCount = 32
): VpvrResult | null {
  if (!Array.isArray(bars) || bars.length === 0) return null;

  const safeBinCount = Math.max(1, Math.min(128, Math.floor(Number.isFinite(binCount) ? binCount : 32)));
  const { fromIndex, toIndex } = clampVisibleWindow(bars.length, visibleRange);

  const visible: UniversalKlineBar[] = [];
  for (let i = fromIndex; i <= toIndex; i++) {
    const b = bars[i];
    if (b && Number.isFinite(b.h) && Number.isFinite(b.l) && Number.isFinite(b.c) && b.l > 0 && b.h >= b.l && b.c > 0) {
      visible.push(b);
    }
  }
  if (visible.length === 0) return null;

  const traded = visible.filter((bar) => bar.hasTrades !== false);
  if (traded.length === 0) return null;

  const allKnownTurnover = traded.every(hasKnownPositiveTurnover);
  const weightMode: "turnover" | "equal" = allKnownTurnover ? "turnover" : "equal";

  const weighted: Array<{ bar: UniversalKlineBar; weight: number }> = [];
  let minLow = Infinity;
  let maxHigh = -Infinity;
  let totalWeight = 0;

  for (const bar of traded) {
    const w = allKnownTurnover ? bar.turnoverYi : 1;
    weighted.push({ bar, weight: w });
    totalWeight += w;
    if (bar.l < minLow) minLow = bar.l;
    if (bar.h > maxHigh) maxHigh = bar.h;
  }
  if (weighted.length === 0 || totalWeight <= 0 || !Number.isFinite(minLow) || !Number.isFinite(maxHigh)) {
    return null;
  }

  // Strictly use last visible bar close to prevent future-quote leakage on historical viewports.
  const referencePrice = visible[visible.length - 1].c;
  const isHistoricalWindow = toIndex < bars.length - 1;

  if (maxHigh - minLow <= 1e-9) {
    const mid = (minLow + maxHigh) / 2;
    const isProfit = mid <= referencePrice;
    return {
      bins: [{
        index: 0, low: minLow, high: maxHigh, mid, weight: totalWeight, share: 1,
        isPoc: true, inValueArea: true, zone: isProfit ? "profit" : "trapped",
      }],
      minLow, maxHigh, pocIndex: 0, pocPrice: mid, pocShare: 1,
      valPrice: minLow, vahPrice: maxHigh, avgCost: mid, referencePrice, isHistoricalWindow,
      profitRatioPct: isProfit ? 100 : 0, totalWeight, weightMode,
      barCount: weighted.length, fromIndex, toIndex,
    };
  }

  const step = (maxHigh - minLow) / safeBinCount;
  const weights = new Float64Array(safeBinCount);

  for (const { bar, weight } of weighted) {
    const span = bar.h - bar.l;
    if (span <= 1e-12) {
      const idx = Math.min(safeBinCount - 1, Math.max(0, Math.floor((bar.c - minLow) / step)));
      weights[idx] += weight;
      continue;
    }
    const first = Math.max(0, Math.floor((bar.l - minLow) / step));
    const last = Math.min(safeBinCount - 1, Math.floor((bar.h - minLow) / step));
    for (let k = first; k <= last; k++) {
      const binLow = minLow + k * step;
      const binHigh = k === safeBinCount - 1 ? maxHigh : minLow + (k + 1) * step;
      const overlap = Math.max(0, Math.min(bar.h, binHigh) - Math.max(bar.l, binLow));
      if (overlap > 0) weights[k] += weight * (overlap / span);
    }
  }

  let sumW = 0;
  let pocIndex = 0;
  for (let k = 0; k < safeBinCount; k++) {
    sumW += weights[k];
    if (weights[k] > weights[pocIndex]) pocIndex = k;
  }
  if (sumW <= 0) return null;

  let vaLow = pocIndex;
  let vaHigh = pocIndex;
  let vaWeight = weights[pocIndex];
  const vaTarget = sumW * VALUE_AREA_RATIO;
  while (vaWeight < vaTarget && (vaLow > 0 || vaHigh < safeBinCount - 1)) {
    const leftW = vaLow > 0 ? weights[vaLow - 1] : -1;
    const rightW = vaHigh < safeBinCount - 1 ? weights[vaHigh + 1] : -1;
    if (leftW >= rightW && vaLow > 0) {
      vaLow -= 1;
      vaWeight += weights[vaLow];
    } else if (vaHigh < safeBinCount - 1) {
      vaHigh += 1;
      vaWeight += weights[vaHigh];
    } else {
      break;
    }
  }

  let weightedCostSum = 0;
  let profitWeight = 0;
  const bins: VpvrBin[] = new Array(safeBinCount);

  for (let k = 0; k < safeBinCount; k++) {
    const low = minLow + k * step;
    const high = k === safeBinCount - 1 ? maxHigh : minLow + (k + 1) * step;
    const mid = (low + high) / 2;
    const w = weights[k];
    weightedCostSum += mid * w;

    let zone: "profit" | "trapped" | "split";
    if (high <= referencePrice) {
      profitWeight += w;
      zone = "profit";
    } else if (low >= referencePrice) {
      zone = "trapped";
    } else {
      const frac = Math.min(1, Math.max(0, (referencePrice - low) / (high - low)));
      profitWeight += w * frac;
      zone = "split";
    }

    bins[k] = {
      index: k, low, high, mid, weight: w, share: w / sumW,
      isPoc: k === pocIndex, inValueArea: k >= vaLow && k <= vaHigh, zone,
    };
  }

  return {
    bins, minLow, maxHigh, pocIndex,
    pocPrice: bins[pocIndex].mid, pocShare: bins[pocIndex].share,
    valPrice: bins[vaLow].low, vahPrice: bins[vaHigh].high,
    avgCost: weightedCostSum / sumW, referencePrice, isHistoricalWindow,
    profitRatioPct: Math.min(100, Math.max(0, (profitWeight / sumW) * 100)),
    totalWeight: sumW, weightMode, barCount: weighted.length, fromIndex, toIndex,
  };
}
