import { afterEach, describe, expect, it, vi } from "vitest";
import { historicalQuote } from "@/components/workstation/historicalQuote";
import type { UniversalKlineResponse } from "@/types/terminal";
import { observeDeskClock } from "../deskClock";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const shanghai = (value: string) => new Date("2026-12-" + value + "+08:00");

describe("今日预案后台恢复", () => {
  it.each([
    ["04T15:04:50", "04T15:05:05", "04T15:10:00"],
    ["03T23:59:50", "04T00:00:05", "04T08:45:00"],
    ["04T11:29:50", "04T11:30:05", "04T11:45:00"],
    ["04T12:59:50", "04T13:00:05", "04T13:00:06"],
    ["04T09:15:00", "04T09:15:15", "04T09:15:20"],
    ["04T10:00:00", "04T10:01:00", "04T10:01:05"],
  ])("隐藏跨过 %s，恢复时只发一次读取并清理监听", (start, hidden, visible) => {
    vi.useFakeTimers({ now: shanghai(start) });
    const doc = Object.assign(new EventTarget(), { visibilityState: "hidden" });
    const win = Object.assign(new EventTarget(), { setInterval, clearInterval });
    vi.stubGlobal("document", doc);
    vi.stubGlobal("window", win);
    const refresh = vi.fn();
    const dispose = observeDeskClock(null, refresh);
    vi.setSystemTime(shanghai(hidden).getTime() - 15_000);
    vi.advanceTimersByTime(15_000);
    expect(refresh).not.toHaveBeenCalled();
    vi.setSystemTime(shanghai(visible));
    doc.visibilityState = "visible";
    doc.dispatchEvent(new Event("visibilitychange"));
    win.dispatchEvent(new Event("focus"));
    expect(refresh).toHaveBeenCalledTimes(1);
    dispose?.();
    expect(vi.getTimerCount()).toBe(0);
    vi.setSystemTime(shanghai("07T10:00:00"));
    doc.dispatchEvent(new Event("visibilitychange"));
    win.dispatchEvent(new Event("focus"));
    expect(refresh).toHaveBeenCalledTimes(1);
  });
  it("冻结期间完全没有定时回调也能通过聚焦补读", () => {
    vi.useFakeTimers({ now: shanghai("04T15:04:50") });
    const win = Object.assign(new EventTarget(), { setInterval, clearInterval });
    vi.stubGlobal("document", Object.assign(new EventTarget(), { visibilityState: "visible" }));
    vi.stubGlobal("window", win);
    const refresh = vi.fn();
    expect(observeDeskClock("2026-12-03", refresh)).toBeUndefined();
    const stop = observeDeskClock(null, refresh);
    vi.setSystemTime(shanghai("04T15:10:00"));
    win.dispatchEvent(new Event("focus"));
    expect(refresh).toHaveBeenCalledOnce();
    stop?.();
  });
});

describe("回看截至 12 月 3 日", () => {
  const day = "2026-12-03";
  const data = {
    latest_trade_date: "2026-12-04", intraday_available: true, intraday_bars: [{ time: "09:30", price: 99 }],
    bars: [1, 2, 3, 4].map(i => ({
      iso: "2026-12-0" + i, o: 10, h: i === 4 ? 99 : 10 + i, l: 9, c: i === 4 ? 99 : 10 + i,
      turnoverYi: 1, prev: 10,
    })),
    quote: { price: 99 }, chip_bins: [{ price: 99 }], period: "day",
  } as UniversalKlineResponse;
  it("日 K、图头、周线最高和收盘只用截至该日的日线", () => {
    const daily = historicalQuote(data, "day", day)!;
    expect(daily.bars.map((b) => b.iso)).toEqual(["2026-12-01", "2026-12-02", day]);
    expect(daily.latest_trade_date).toBe(day);
    expect(daily.quote.price).toBe(13);
    expect(daily.chip_bins).toEqual([]);
    const weekly = historicalQuote(data, "week", day)!;
    expect(weekly.bars).toHaveLength(1);
    expect(weekly.bars[0]).toMatchObject({ iso: day, h: 13, c: 13, turnoverYi: 3 });
    expect(data.bars[0].c).toBe(11);
    expect(historicalQuote(data, "day", "2026-11-30")).toBeNull();
  });
  it("只有明确对应回看日的分时才能展示", () => {
    expect(historicalQuote(data, "intraday", day)?.intraday_bars).toEqual([]);
    const matched = { ...data, latest_trade_date: day, bars: data.bars.slice(0, 3) };
    expect(historicalQuote(matched, "intraday", day)?.intraday_bars).toEqual(matched.intraday_bars);
  });
});
