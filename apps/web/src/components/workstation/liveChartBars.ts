import { sanitizeAshareBars } from "@/lib/klineHelpers";
import type { LiveTick, UniversalKlineBar } from "@/types/terminal";
import { withLiveCandle } from "./klineSeries";
import { computeVisibleVpvr, type VpvrResult, type VpvrVisibleRange } from "./vpvrCalc";

/**
 * Single source of truth for sanitized + live-tick-adjusted K-line bars shared
 * by ProKlineChart, VPVR pinning, Markdown export, and PNG poster rendering.
 */
export function resolveEffectiveKlineBars(
  bars: readonly UniversalKlineBar[] | null | undefined,
  symbol: string,
  liveTick?: LiveTick
): UniversalKlineBar[] {
  if (!bars?.length) return [];
  const clean = sanitizeAshareBars(bars as UniversalKlineBar[]);
  return withLiveCandle(clean, (symbol || "").trim().toUpperCase(), liveTick);
}

/**
 * Single source of truth for visible-range VPVR on live-adjusted bars so the
 * main chart overlay, PNG poster, Markdown summary, and Pin chip never diverge.
 */
export function computeEffectiveVisibleVpvr(
  bars: readonly UniversalKlineBar[] | null | undefined,
  symbol: string,
  liveTick: LiveTick | undefined,
  visibleRange: VpvrVisibleRange | null,
  binCount = 32
): VpvrResult | null {
  const effective = resolveEffectiveKlineBars(bars, symbol, liveTick);
  if (effective.length === 0) return null;
  return computeVisibleVpvr(effective, visibleRange, null, binCount);
}
