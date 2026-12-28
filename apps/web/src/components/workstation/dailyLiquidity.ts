import type { StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { observedAmount } from "@/lib/klineHelpers";
import type { UniversalKlineResponse } from "@/types/terminal";

interface TurnoverCand {
  source: "intraday" | "day" | "backend";
  date: string;
  observedAtMs: number | null;
  updatedAt: number;
  amount: number;
}

function observationTime(raw: string | null | undefined, tradeDate: string): number | null {
  const parts = raw?.trim().match(
    /^(?:(\d{4}-\d{2}-\d{2})[T ])?(\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(Z|[+-]\d{2}:?\d{2})?$/i
  );
  if (!parts) return null;
  const [, date, time, offset] = parts;
  const ms = Date.parse(`${date || tradeDate}T${time}${offset || "+08:00"}`);
  return Number.isFinite(ms) ? ms : null;
}

function extractChartTurnover(
  data: UniversalKlineResponse | null | undefined,
  expectedPeriod: "day" | "intraday",
  symbol: string,
  updatedAt: number
): TurnoverCand | null {
  if (!data || data.period !== expectedPeriod) return null;
  if (data.symbol.toUpperCase() !== symbol.toUpperCase()) return null;
  const amount = observedAmount(data.quote);
  if (amount === undefined) return null;
  const lastBar = data.bars?.length ? data.bars[data.bars.length - 1] : undefined;
  const date = (data.latest_trade_date || lastBar?.iso || "").slice(0, 10);
  const observedAtMs =
    observationTime(data.fetched_at, date) ?? observationTime(lastBar?.iso, date);
  return { source: expectedPeriod, date, observedAtMs, updatedAt, amount };
}

function pickFreshestTurnover(cands: TurnoverCand[]): TurnoverCand | null {
  if (cands.length === 0) return null;
  const dated = cands.filter((c) => c.date.length === 10);
  const pool =
    dated.length > 0
      ? (() => {
          const maxDate = dated.reduce((m, c) => (c.date > m ? c.date : m), "");
          return dated.filter((c) => c.date === maxDate);
        })()
      : cands;
  if (pool.length === 1) return pool[0];
  return pool.reduce((best, cur) => {
    if (
      best.observedAtMs !== null &&
      cur.observedAtMs !== null &&
      best.observedAtMs !== cur.observedAtMs
    ) {
      return cur.observedAtMs > best.observedAtMs ? cur : best;
    }
    if (cur.amount !== best.amount) {
      return cur.amount > best.amount ? cur : best;
    }
    return cur.updatedAt > best.updatedAt ? cur : best;
  });
}

/**
 * Resolves the freshest daily-grade turnover (in 亿元) for pre-trade liquidity checks.
 * Strictly ignores week/month aggregated chart data and historical mode live caches.
 */
export function resolveFreshDailyTurnoverYi(params: {
  symbol: string;
  isHistorical?: boolean;
  fundamentals?: StockFundamentalsResponse | null;
  fundamentalsUpdatedAt?: number;
  dayChart?: UniversalKlineResponse | null;
  dayChartUpdatedAt?: number;
  intradayChart?: UniversalKlineResponse | null;
  intradayChartUpdatedAt?: number;
}): number | undefined {
  if (params.isHistorical) return undefined;
  const cands: TurnoverCand[] = [];
  const intradayCand = extractChartTurnover(
    params.intradayChart,
    "intraday",
    params.symbol,
    params.intradayChartUpdatedAt ?? 0
  );
  const dayCand = extractChartTurnover(
    params.dayChart,
    "day",
    params.symbol,
    params.dayChartUpdatedAt ?? 0
  );
  if (intradayCand) cands.push(intradayCand);
  if (dayCand) cands.push(dayCand);

  const backendAmt = params.fundamentals?.latest_turnover_yi;
  if (typeof backendAmt === "number" && Number.isFinite(backendAmt) && backendAmt >= 0) {
    cands.push({
      source: "backend",
      date: (params.fundamentals?.latest_turnover_date || "").slice(0, 10),
      observedAtMs: null,
      updatedAt: params.fundamentalsUpdatedAt ?? 0,
      amount: backendAmt,
    });
  }
  const winner = pickFreshestTurnover(cands);
  return winner && winner.source !== "backend" ? winner.amount : undefined;
}
