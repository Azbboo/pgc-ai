import { describe, expect, it } from "vitest";
import type { LiveTick, UniversalKlineResponse } from "@/types/terminal";
import { relativeSeries } from "../relativeSeries";

const a = "600410.SH",
  b = "600519.SH";
function stock(symbol: string, closes: number[], days = [1, 2, 3, 4]): UniversalKlineResponse {
  const bars = closes.map((c, i) => ({ iso: "2026-12-0" + days[i], c }));
  return {
    symbol,
    period: "day",
    range: "6m",
    latest_trade_date: bars.at(-1)?.iso,
    bars,
  } as UniversalKlineResponse;
}
const now = new Date("2026-12-04T02:00:40Z");
const tick = (symbol: string, price: number) =>
  ({ symbol, trade_date: "2026-12-04", synced_at: "2026-12-04T02:00:30Z", price, pct_chg: 1 }) as LiveTick;

describe("common price history", () => {
  it("uses shared closes and breaks the line across a missing observation", () => {
    const res = relativeSeries(stock(a, [10, 11, 0, 15]), stock(b, [20, 21, 22, 23]));
    expect(res).toMatchObject({ a: 50, b: 15, gaps: true, count: 3, live: false });
    expect("points" in res && res.points.at(-2)).toEqual({ day: "", a: null, b: null });
  });

  it("never reports a tie when the period, symbol, basis or observations are incompatible", () => {
    const p = stock(a, [10, 11]),
      q = stock(b, [20, 21]);
    for (const other of [
      p,
      { ...q, period: "week" as const },
      { ...q, adj_applied: true },
      stock(b, [NaN, 20]),
      null,
    ])
      expect(relativeSeries(p, other)).toHaveProperty("reason");
  });

  it("does not splice a late, unmatched, one-sided or wrong-day tick into a relative series", () => {
    const p = stock(a, [10, 10, 10, 10]),
      q = stock(b, [20, 20, 20, 20]);
    const pa = tick(a, 11),
      qb = tick(b, 24);
    expect(relativeSeries(p, q, pa, qb, now)).toMatchObject({ a: 10, b: 20, live: true });
    for (const other of [
      undefined,
      pa,
      { ...qb, trade_date: "2026-12-03" },
      { ...qb, synced_at: "2026-12-04T01:30:00Z" },
    ])
      expect(relativeSeries(p, q, pa, other, now)).toMatchObject({ a: 0, b: 0, live: false });
    expect(relativeSeries(stock(a, [10, 10, 10]), q, pa, qb, now)).toMatchObject({
      end: "2026-12-03",
      live: false,
    });
  });
});
