import { nextSession } from "@/lib/domesticSession";
import { chartTick } from "@/lib/domesticQuote";
import type { LiveTick, UniversalKlineResponse as Quote } from "@/types/terminal";

interface Point {
  day: string;
  a: number | null;
  b: number | null;
}

type Result =
  | { reason: string }
  | {
      points: Point[];
      start: string;
      end: string;
      count: number;
      gaps: boolean;
      live: boolean;
      a: number;
      b: number;
      adjusted: boolean;
    };

function closing(data: Quote) {
  const closes = new Map<string, number>();
  for (const bar of data.bars.slice(-60)) {
    if (/^\d{4}-\d{2}-\d{2}$/.test(bar.iso) && Number.isFinite(bar.c) && bar.c > 0)
      closes.set(bar.iso, bar.c);
  }
  return closes;
}

function hasGap(prev: string, day: string, period: Quote["period"]) {
  if (period === "day") {
    const expected = nextSession(prev);
    if (expected) return expected !== day;
  }
  const days = (Date.parse(day) - Date.parse(prev)) / 86400000;
  return days > (period === "month" ? 45 : period === "week" ? 12 : 4);
}

/** Compare returns on a common close-to-close interval. A missing observation
 * breaks both lines. Never graft today's price onto a historical end point. */
export function relativeSeries(
  primary: Quote | null,
  secondary: Quote | null,
  first?: LiveTick,
  second?: LiveTick,
  now = new Date()
): Result {
  if (!primary || !secondary) return { reason: "等待两只股票的行情" };
  if (primary.symbol === secondary.symbol) return { reason: "请选择两只不同的股票" };
  if (primary.period !== secondary.period || primary.range !== secondary.range)
    return { reason: "等待相同周期的行情" };
  if (!!primary.adj_applied !== !!secondary.adj_applied)
    return { reason: "两图复权口径不同，切换为不复权可对比" };
  const a = closing(primary),
    b = closing(secondary);
  const shared = [...a.keys()].filter((d) => b.has(d)).sort();
  if (shared.length < 2) return { reason: "相同日期不足两期，扩大时间范围再对比" };
  const start = shared[0],
    end = shared[shared.length - 1];
  const baseA = a.get(start)!,
    baseB = b.get(start)!;
  const liveA = chartTick(primary.symbol, primary, first, now);
  const liveB = chartTick(secondary.symbol, secondary, second, now);
  const live = !!(liveA && liveB && liveA.trade_date === end && liveB.trade_date === end);
  if (live) {
    a.set(end, liveA.price);
    b.set(end, liveB.price);
  }
  const points: Point[] = [];
  const relative = (price: number, base: number) => Number(((price / base - 1) * 100).toFixed(2));
  shared.forEach((day, i) => {
    const prior = shared[i - 1];
    if (prior && hasGap(prior, day, primary.period)) points.push({ day: "", a: null, b: null });
    points.push({ day, a: relative(a.get(day)!, baseA), b: relative(b.get(day)!, baseB) });
  });
  const last = points[points.length - 1];
  if (points.some((p) => p.day && (!Number.isFinite(p.a) || !Number.isFinite(p.b))))
    return { reason: "部分价格异常，暂不对比" };
  return {
    points,
    start,
    end,
    count: shared.length,
    gaps: points.length > shared.length,
    live,
    a: last.a!,
    b: last.b!,
    adjusted: !!primary.adj_applied,
  };
}
