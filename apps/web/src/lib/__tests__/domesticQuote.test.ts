import { describe, expect, it } from "vitest";
import { chartTick, currentMark, domesticQuote, quoteTitle } from "../domesticQuote";
import type { UniversalKlineResponse } from "@/types/market";
import { useRealtimeTickStore } from "@/stores/useRealtimeTickStore";

const day = "2026-12-08",
  symbol = "600410.SH";
const now = new Date(day + "T10:08:05+08:00");
const base = { day: "2026-12-07", price: 10, change: -0.1 };
const sample = {
  symbol,
  trade_date: day,
  price: 11,
  pct_chg: 2,
  vwap: null,
  is_snapshot: true,
  synced_at: day + "T10:06:22+08:00",
};

describe("日线收盘与盘中快照", () => {
  it("未到收盘不借用当天的历史记录，缺涨跌幅不继承昨收", () => {
    const fresh = domesticQuote(symbol, base, { ...sample, pct_chg: null }, now);
    expect(fresh).toMatchObject({ current: true, price: 11, change: null, stamp: "10:06" });
    expect(quoteTitle(fresh)).toContain(day);
    const delayed = new Date(day + "T10:09:23+08:00");
    expect(domesticQuote(symbol, base, sample, delayed)).toMatchObject({ ...base, current: false });
    expect(domesticQuote(symbol, base, { ...sample, synced_at: null }, now)).toMatchObject(base);
    expect(domesticQuote(symbol, { ...base, day }, undefined, now).price).toBeNull();
    expect(
      domesticQuote(symbol, base, { ...sample, synced_at: null }, new Date(day + "T15:05:00+08:00")).day
    ).toBe(day);
  });
  it("错误日期、其他标的、午间休息、无时区、未来和异常价格不覆盖", () => {
    for (const patch of [
      { price: 0 },
      { price: NaN },
      { symbol: "600519.SH" },
      { trade_date: base.day },
      { synced_at: day + "T10:08:02" },
      { synced_at: day + "T10:08:06+08:00" },
      { synced_at: null },
    ]) {
      expect(currentMark(symbol, { ...sample, ...patch }, now)).toBeNull();
    }
    const lunch = new Date(day + "T11:31:01+08:00");
    expect(currentMark(symbol, { ...sample, synced_at: day + "T11:30:00+08:00" }, lunch)).toBeNull();
    const old = { ...sample, synced_at: null, trade_date: "2026-12-04" };
    expect(domesticQuote(symbol, base, old, now)).toMatchObject(base);
    expect(domesticQuote(symbol, {}, old, now).price).toBe(11);
  });
  it("不把其他图表、已收盘、复权或更新较晚的行情覆盖掉", () => {
    const data = { symbol, period: "day", latest_trade_date: day } as UniversalKlineResponse;
    expect(chartTick(symbol, data, sample, now)).toEqual(sample);
    for (const patch of [
      { period: "week" as const },
      { is_closed_final: true },
      { adj_applied: true },
      { symbol: "300750.SZ" },
      { latest_trade_date: base.day },
      { fetched_at: day + "T10:07:00+08:00" },
    ]) {
      expect(chartTick(symbol, { ...data, ...patch }, sample, now)).toBeUndefined();
    }
  });
  it("拒绝同日乱序的更新", () => {
    const before = useRealtimeTickStore.getState();
    try {
      useRealtimeTickStore.setState({ liveTicks: {} });
      before.applyLiveTicks([sample, { ...sample, synced_at: day + "T10:05:00+08:00", price: 9 }]);
      expect(useRealtimeTickStore.getState().liveTicks[symbol]).toEqual(sample);
    } finally {
      useRealtimeTickStore.setState(before);
    }
  });
});
