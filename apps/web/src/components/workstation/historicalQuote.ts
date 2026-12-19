import { observedAmount, sanitizeAshareBars } from "@/lib/klineHelpers";
import type { KlinePeriod, UniversalKlineBar as Bar, UniversalKlineResponse as Quote } from "@/types/terminal";

// A published weekly bar can already contain Friday's close when reviewing Thursday.
function weeks(days: Bar[]) {
  const result: Bar[] = [];
  let lastWeek: number | undefined;
  for (const day of days) {
    const week = Math.floor((Date.parse(day.iso) / 86_400_000 + 3) / 7);
    const current = result.at(-1);
    if (week !== lastWeek || !current) {
      lastWeek = week;
      result.push({ ...day, vMult: null });
      continue;
    }
    const a = observedAmount(current), b = observedAmount(day);
    current.iso = day.iso;
    current.h = Math.max(current.h, day.h);
    current.l = Math.min(current.l, day.l);
    current.c = day.c;
    current.hasTrades ||= day.hasTrades;
    current.turnoverKnown = a != null && b != null;
    if (a != null && b != null) current.turnoverYi = a + b;
  }
  for (const [i, bar] of result.entries()) {
    const avg = (n: number) => i + 1 < n ? 0 :
      result.slice(i + 1 - n, i + 1).reduce((sum, x) => sum + x.c, 0) / n;
    bar.ma5 = avg(5);
    bar.ma10 = avg(10);
    bar.ma20 = avg(20);
    bar.ma60 = avg(60);
    if (bar.prev > 0) bar.pctChg = (bar.c / bar.prev - 1) * 100;
  }
  return result;
}

export function historicalQuote(data: Quote, period: KlinePeriod, day: string): Quote | null {
  const days = sanitizeAshareBars(data.bars).filter((b) => b.iso <= day && Number.isFinite(Date.parse(b.iso)));
  const bars = period === "week" ? weeks(days) : days;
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
