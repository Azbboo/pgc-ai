import { observedAmount, sanitizeAshareBars } from "@/lib/klineHelpers";
import type {
  KlineMarkersPayload,
  KlinePeriod,
  UniversalKlineBar as Bar,
  UniversalKlineResponse as Quote,
} from "@/types/terminal";

function roundTo(n: number, digits: number) {
  const factor = 10 ** digits;
  return Math.round(n * factor) / factor;
}

function computeEma(values: number[], period: number): number[] {
  if (!values.length) return [];
  const k = 2 / (period + 1);
  const out = [values[0]];
  for (let i = 1; i < values.length; i += 1) {
    out.push(values[i] * k + out[i - 1] * (1 - k));
  }
  return out;
}

// A published weekly or monthly bar can already contain later closes in the period.
// Aggregate OHLCV first, then strictly recalculate MA, BOLL, and MACD to match chart_history.py.
function aggregateByBucket(days: Bar[], bucketOf: (iso: string) => string | number) {
  const result: Bar[] = [];
  let lastBucket: string | number | undefined;
  for (const day of days) {
    const bucket = bucketOf(day.iso);
    const current = result.at(-1);
    if (bucket !== lastBucket || !current) {
      const prevClose = current?.c ?? day.prev;
      lastBucket = bucket;
      result.push({ ...day, prev: prevClose, vMult: null });
      continue;
    }
    const a = observedAmount(current), b = observedAmount(day);
    current.iso = day.iso;
    current.h = Math.max(current.h, day.h);
    current.l = Math.min(current.l, day.l);
    current.c = day.c;
    current.hasTrades ||= day.hasTrades;
    current.turnoverKnown = a != null && b != null;
    if (a != null && b != null) current.turnoverYi = roundTo(a + b, 2);
  }
  const closes = result.map((bar) => bar.c);
  const ema12 = computeEma(closes, 12);
  const ema26 = computeEma(closes, 26);
  const difArr = ema12.map((a, i) => a - ema26[i]);
  const deaArr = computeEma(difArr, 9);
  const histArr = difArr.map((d, i) => 2 * (d - deaArr[i]));

  for (const [i, bar] of result.entries()) {
    const avg = (n: number) =>
      i + 1 < n ? 0 : closes.slice(i + 1 - n, i + 1).reduce((sum, x) => sum + x, 0) / n;
    const ma5 = avg(5);
    const ma10 = avg(10);
    const ma20 = avg(20);
    const ma60 = avg(60);
    const w20 = i >= 19 ? closes.slice(i - 19, i + 1) : [];
    const std20 = w20.length ? Math.sqrt(w20.reduce((s, x) => s + (x - ma20) ** 2, 0) / 20) : 0;

    bar.ma5 = roundTo(ma5, 2);
    bar.ma10 = roundTo(ma10, 2);
    bar.ma20 = roundTo(ma20, 2);
    bar.ma60 = roundTo(ma60, 2);
    bar.bollU = w20.length ? roundTo(ma20 + 2 * std20, 2) : 0;
    bar.bollL = w20.length ? roundTo(Math.max(0.01, ma20 - 2 * std20), 2) : 0;
    bar.dif = roundTo(difArr[i], 3);
    bar.dea = roundTo(deaArr[i], 3);
    bar.macd = roundTo(histArr[i], 3);
    if (bar.prev > 0) bar.pctChg = roundTo((bar.c / bar.prev - 1) * 100, 2);
  }
  return result;
}

function barUnadjustedPct(bar: Bar): number {
  if (Number.isFinite(bar.pctChg) && (bar.pctChg !== 0 || bar.prev <= 0 || bar.c === bar.prev)) {
    return roundTo(bar.pctChg, 2);
  }
  if (bar.prev > 0) return roundTo(((bar.c - bar.prev) / bar.prev) * 100, 2);
  return 0;
}

function rewriteHistoricalMarkerDetail(
  detail: string,
  rawClose: number | null,
  rawPct: number | null
): string {
  const priceStr = rawClose != null ? rawClose.toFixed(2) : "—";
  // Strictly prefix-anchored price rewrite with negative lookahead excluding percentages (%).
  let next = detail
    .replace(/(封死涨停\s+)[¥￥]?\d+(?:\.\d+)?(?!\s*%)/g, `$1${priceStr}`)
    .replace(/((?:收|收盘价?|价位?|报)\s*)[¥￥]?\d+(?:\.\d+)?(?!\s*%)/g, `$1${priceStr}`);
  if (rawPct != null && Number.isFinite(rawPct)) {
    const pctStr = `${rawPct >= 0 ? "+" : ""}${rawPct.toFixed(2)}%`;
    next = next.replace(/\(\s*[+-]?\d+(?:\.\d+)?%\s*\)/g, `(${pctStr})`);
  } else {
    next = next.replace(/\(\s*[+-]?\d+(?:\.\d+)?%\s*\)/g, "(—)");
  }
  return next;
}

export function historicalMarkers(
  payload: KlineMarkersPayload,
  day: string,
  unadjustedBars?: Bar[]
): KlineMarkersPayload {
  const barByDate = new Map(
    (unadjustedBars ?? []).filter((b) => b.iso <= day).map((b) => [b.iso, b])
  );
  // In historical cutoff mode, ALWAYS sanitize/override marker prices even if unadjustedBars is empty,
  // so stale qfq split-adjusted prices can never pass through.
  const markers = payload.markers
    .filter((m) => m.date <= day)
    .map((m) => {
      const bar = barByDate.get(m.date);
      const rawClose = bar ? roundTo(bar.c, 2) : null;
      const rawPct = bar ? barUnadjustedPct(bar) : null;
      return {
        ...m,
        close: rawClose,
        pct_chg: rawPct,
        detail: rewriteHistoricalMarkerDetail(m.detail, rawClose, rawPct),
      };
    });

  let zt_count = 0;
  let zb_count = 0;
  let lhb_count = 0;
  let high_conf_lhb_count = 0;
  for (const m of markers) {
    const isZt = m.kind === "zt" || m.short_label.startsWith("板·") || m.detail.includes("涨停上榜");
    const isZb = m.kind === "zb" || m.short_label.startsWith("炸·") || m.detail.includes("炸板上榜");
    if (isZt) zt_count += 1;
    if (isZb) zb_count += 1;
    if (m.kind === "lhb_buy" || m.kind === "lhb_sell") {
      lhb_count += 1;
      // Backend tags "真席买" iff a HIGH-grade HOT/INST buy seat existed prior to seats[:8] truncation.
      const hasHighBuy =
        m.short_label.includes("真席买") ||
        (m.seats.length > 0
          ? m.seats.some(
              (s) => s.side === "BUY" && s.auth_grade === "HIGH" && (s.role_type === "HOT" || s.role_type === "INST")
            )
          : m.auth_grade === "HIGH" && m.kind === "lhb_buy");
      if (hasHighBuy) high_conf_lhb_count += 1;
    }
  }
  return {
    ...payload,
    markers,
    summary: {
      zt_count,
      zb_count,
      lhb_count,
      high_conf_lhb_count,
      latest_dna_tag: markers.at(-1)?.short_label ?? "",
    },
  };
}

export function historicalQuote(data: Quote, period: KlinePeriod, day: string): Quote | null {
  const days = sanitizeAshareBars(data.bars).filter((b) => b.iso <= day && Number.isFinite(Date.parse(b.iso)));
  const bars =
    period === "week"
      ? aggregateByBucket(days, (iso) => Math.floor((Date.parse(iso) / 86_400_000 + 3) / 7))
      : period === "month"
        ? aggregateByBucket(days, (iso) => iso.slice(0, 7))
        : days;
  const last = bars.at(-1);
  // Minute timestamps only carry HH:mm. Require an explicit matching session before displaying them.
  const intraday = period === "intraday" && data.latest_trade_date === day && data.intraday_available
    ? data.intraday_bars ?? [] : [];
  if (!last && !intraday.length) return null;
  const quote = last ? {
    price: last.c, prevClose: last.prev ?? bars.at(-2)?.c, open: last.o, high: last.h, low: last.l,
    pctChg: last.pctChg, turnoverYi: last.turnoverYi, turnoverKnown: last.turnoverKnown, volMult: last.vMult,
    ma5: last.ma5, ma10: last.ma10, ma20: last.ma20, ma60: last.ma60,
    dif: last.dif, dea: last.dea, macd: last.macd,
  } : null;
  return {
    ...data, period, bars, bar_count: bars.length, is_closed_final: true, fetched_at: null,
    latest_trade_date: intraday.length ? day : last?.iso ?? null,
    intraday_bars: intraday, intraday_available: !!intraday.length,
    chip_bins: [], curated: null, quote: quote ?? data.quote,
  };
}
