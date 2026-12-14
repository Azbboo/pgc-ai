import type { LiveTick } from "@/types/core";
import type { UniversalKlineResponse } from "@/types/market";
import { calendarState, cnSession, expectedClose } from "./domesticSession";

type Mark = { day?: string | null; price?: number | null; change?: number | null };
type Quote = { day: string; price: number | null; change: number | null; stamp: string; current: boolean };
const validPrice = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x) && x > 0;
const pct = (x: number | null | undefined) => (x != null && Number.isFinite(x) ? x : null);
const empty: Quote = { day: "", price: null, change: null, stamp: "待行情", current: false };

function timeOf(day: string, stamp: string, now: Date) {
  if (!stamp || !/(Z|[+-]\d{2}:\d{2})$/.test(stamp)) return "";
  const at = new Date(stamp);
  const age = now.getTime() - at.getTime();
  if (!Number.isFinite(age) || age < 0 || age > 180_000) return "";
  const receipt = cnSession(at),
    clock = cnSession(now);
  const during = (n: number) => (n >= 570 && n <= 690) || (n >= 780 && n <= 900);
  if (
    clock.state !== "trading" ||
    receipt.day !== day ||
    day !== clock.day ||
    !during(receipt.minute) ||
    !during(clock.minute)
  )
    return "";
  return new Date(at.getTime() + 8 * 3600_000).toISOString().slice(11, 16);
}

/** Publication time belongs to an instrument's refresh, never the socket heartbeat. */
export function currentMark(symbol: string, tick: LiveTick | undefined, now: Date) {
  if (
    !tick?.trade_date ||
    !tick.synced_at ||
    !tick.symbol ||
    tick.symbol.toUpperCase() !== symbol.toUpperCase() ||
    !validPrice(tick.price)
  )
    return null;
  const stamp = timeOf(tick.trade_date, tick.synced_at, now);
  if (!stamp) return null;
  return { day: tick.trade_date, price: tick.price, change: pct(tick.pct_chg), stamp, current: true };
}

export function domesticQuote(symbol: string, base: Mark, tick: LiveTick | undefined, now: Date): Quote {
  const fresh = currentMark(symbol, tick, now);
  if (fresh) return fresh;
  const end = expectedClose(now);
  const possible = (day?: string | null): day is string =>
    !!day && calendarState(day) === "trading" && (end ? day <= end : day < cnSession(now).day);
  const known = possible(base.day) && validPrice(base.price);
  if (
    tick?.is_snapshot &&
    !tick.synced_at &&
    tick.symbol?.toUpperCase() === symbol.toUpperCase() &&
    possible(tick.trade_date) &&
    validPrice(tick.price) &&
    (!known || tick.trade_date > (base.day ?? ""))
  ) {
    return {
      price: tick.price,
      change: pct(tick.pct_chg),
      day: tick.trade_date,
      stamp: tick.trade_date.slice(5),
      current: false,
    };
  }
  if (!known || !base.day || !base.price) return empty;
  return {
    price: base.price,
    change: pct(base.change),
    day: base.day,
    stamp: base.day.slice(5),
    current: false,
  };
}

/** Chart overlays must use the same symbol, date, period and price basis as the candles. */
export function chartTick(
  symbol: string,
  data: UniversalKlineResponse | null | undefined,
  tick?: LiveTick,
  now = new Date()
) {
  if (
    !data ||
    data.symbol.toUpperCase() !== symbol.toUpperCase() ||
    data.period !== "day" ||
    data.is_closed_final ||
    data.adj_applied ||
    data.latest_trade_date !== tick?.trade_date ||
    !currentMark(symbol, tick, now)
  )
    return undefined;
  if (data.fetched_at && tick?.synced_at && Date.parse(data.fetched_at) > Date.parse(tick.synced_at))
    return undefined;
  return tick;
}

export function quoteTitle(mark: Quote) {
  return mark.current
    ? mark.day + " " + mark.stamp + " 同步的盘中快照"
    : mark.day
      ? mark.day + " 收盘"
      : "暂无可核对的行情";
}
