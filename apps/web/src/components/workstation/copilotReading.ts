import { calendarState, nextSession } from "@/lib/domesticSession";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

type Day = Pick<
  UniversalKlineBar,
  "iso" | "o" | "h" | "l" | "c" | "prev" | "turnoverYi" | "turnoverKnown" | "hasTrades"
>;
type DailyQuote = Pick<
  UniversalKlineResponse,
  "symbol" | "period" | "is_closed_final" | "data_origin" | "latest_trade_date" | "adj_applied"
> & { bars: Day[] };
const positive = (n?: number): n is number => n != null && Number.isFinite(n) && n > 0;

function validDay(day: Day) {
  if (!day?.hasTrades || calendarState(day.iso) !== "trading") return false;
  return (
    [day.o, day.c, day.h, day.l].every(positive) &&
    day.l <= Math.min(day.o, day.c) &&
    day.h >= Math.max(day.o, day.c)
  );
}

function relative(current: number, base?: number) {
  if (!positive(base) || !positive(current)) return null;
  const change = 100 * (current / base - 1);
  return Number.isFinite(change) ? Number(change.toFixed(2)) : null;
}

function mean(days: Day[], count: number, key: "c" | "turnoverYi" = "c") {
  if (days.length < count) return null;
  const values = days
    .slice(-count)
    .map((day) => (key === "turnoverYi" && day.turnoverKnown === false ? 0 : day[key]));
  if (!values.every(positive)) return null;
  const value = values.reduce((sum, n) => sum + n, 0) / count;
  return Number.isFinite(value) ? value : null;
}

function describe(day: Day, closed: boolean) {
  const open = !positive(day.prev) ? "" : day.o === day.prev ? "平开" : day.o > day.prev ? "高开" : "低开";
  if (day.o === day.c) return closed ? "开收持平" : "现价与开盘持平";
  if (!open) return (closed ? "收盘" : "现价") + (day.c > day.o ? "高于开盘" : "低于开盘");
  if (day.c > day.o) return open + (day.o < day.prev ? "回升" : "走强");
  return open + (day.o > day.prev ? "回落" : "走弱");
}

/** A snapshot is not a closing price. Compare full-day turnover only after the close. */
export function copilotReading(symbol: string, data: DailyQuote | null) {
  if (
    !data ||
    data.symbol !== symbol ||
    data.period !== "day" ||
    !["live", "offline", "cached"].includes(data.data_origin) ||
    !data.bars?.length
  )
    return null;
  const day = data.bars.at(-1)!;
  if (!validDay(day) || (data.latest_trade_date && data.latest_trade_date !== day.iso)) return null;
  // Stop at any invalid or duplicated observation instead of substituting a different trading day.
  const days = [day];
  for (let i = data.bars.length - 2; i >= 0 && days.length < 20; i--) {
    const row = data.bars[i];
    if (!validDay(row) || nextSession(row.iso) !== days[0].iso) break;
    days.unshift(row);
  }
  const closed = data.is_closed_final === true;
  const previous = days.at(-2);
  const ma5 = mean(days, 5),
    ma10 = mean(days, 10),
    ma20 = mean(days, 20);
  const last5 = mean(days.slice(0, -1), 5);
  const priorAmount = mean(days.slice(0, -1), 5, "turnoverYi");
  const line = ma20 ?? ma10 ?? ma5;
  const span = ma20 ? 20 : ma10 ? 10 : ma5 ? 5 : null;
  const offset = line ? relative(day.c, line) : null;
  const above = offset === null || offset === 0 ? "附近" : offset > 0 ? "上方" : "下方";
  const headline = describe(day, closed) + (span ? `，${closed ? "收于" : "位于"}${span}日线${above}` : "");
  const low = Math.min(...days.map((d) => d.l)),
    high = Math.max(...days.map((d) => d.h));
  const position = high > low ? Math.min(100, Math.max(0, (100 * (day.c - low)) / (high - low))) : null;
  const amount = day.turnoverKnown !== false && positive(day.turnoverYi) ? day.turnoverYi : null;
  return {
    day,
    closed,
    headline,
    line,
    above,
    span,
    offset,
    ma5,
    ma10,
    ma20,
    last5,
    amount,
    days,
    count: days.length,
    low,
    high,
    position,
    priorAmount,
    change: relative(day.c, day.prev),
    gap: relative(day.o, day.prev),
    differentBasis: !!previous && positive(day.prev) && Math.abs(previous.c - day.prev) > 0.005,
    amountChange:
      closed && amount && previous?.turnoverKnown !== false ? relative(amount, previous?.turnoverYi) : null,
    amountToMean: closed && amount && priorAmount ? relative(amount, priorAmount) : null,
    source: data.data_origin === "offline" ? "历史日线" : data.data_origin === "cached" ? "缓存日线" : "日线",
    adjustment: data.adj_applied ? "前复权" : "不复权",
  };
}
export type Reading = NonNullable<ReturnType<typeof copilotReading>>;
