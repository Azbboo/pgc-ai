import { describe, expect, it } from "vitest";
import {
  extractEtClockHHMM,
  formatKlineStatusBadge,
  observedAmount,
  periodWords,
  quoteChange,
  sanitizeAshareBars,
} from "../klineHelpers";
import { normalizeUsBarsForChart } from "../usOptionsHelpers";
import { useTerminalStore } from "../../stores/useTerminalStore";
import type { UniversalKlineResponse } from "../../types/terminal";

function makeKlineStub(overrides: Partial<UniversalKlineResponse> = {}): UniversalKlineResponse {
  return {
    symbol: "002213.SZ",
    code: "002213",
    name: "大为股份",
    industry: "半导体",
    period: "day",
    range: "1y",
    bar_count: 1,
    data_origin: "live",
    intraday_available: false,
    fetched_at: "2026-12-07 14:35:00",
    is_closed_final: false,
    latest_trade_date: "2026-12-07",
    stale_reason: null,
    quote: {
      price: 15.2,
      prevClose: 14.8,
      open: 14.9,
      high: 15.5,
      low: 14.7,
      pctChg: 2.7,
      turnoverYi: 3.1,
      volMult: 1.4,
      ma5: 15.0,
      ma10: 14.6,
      ma20: 14.2,
      ma60: 13.5,
      dif: 0.1,
      dea: 0.08,
      macd: 0.04,
    },
    bars: [
      {
        iso: "2026-12-07",
        o: 14.9,
        h: 15.5,
        l: 14.7,
        c: 15.2,
        prev: 14.8,
        pctChg: 2.7,
        turnoverYi: 3.1,
        vMult: 1.4,
        ma5: 15.0,
        ma10: 14.6,
        ma20: 14.2,
        ma60: 13.5,
        bollU: 16.0,
        bollL: 12.4,
        dif: 0.1,
        dea: 0.08,
        macd: 0.04,
      },
    ],
    intraday_bars: [],
    chip_bins: [],
    curated: null,
    ...overrides,
  };
}

describe("K-line real-time hardening & US timezone helpers", () => {
  it("sanitizes, deduplicates, and sorts A-share bars while dropping non-positive OHLC", () => {
    const out = sanitizeAshareBars([
      {
        iso: "2026-12-07T00:00:00",
        o: 10,
        h: 11,
        l: 9.8,
        c: 10.5,
        prev: 10,
        pctChg: 5,
        turnoverYi: 1,
        vMult: 1,
        ma5: 10,
        ma10: 10,
        ma20: 10,
        ma60: 10,
        bollU: 11,
        bollL: 9,
        dif: 0,
        dea: 0,
        macd: 0,
      },
      {
        iso: "2026-12-05",
        o: 0,
        h: 10,
        l: 9,
        c: 9.5,
        prev: 9.5,
        pctChg: 0,
        turnoverYi: 1,
        vMult: 1,
        ma5: 9.5,
        ma10: 9.5,
        ma20: 9.5,
        ma60: 9.5,
        bollU: 10,
        bollL: 9,
        dif: 0,
        dea: 0,
        macd: 0,
      },
      {
        iso: "2026-12-06",
        o: 9.6,
        h: 10.2,
        l: 9.5,
        c: 10.0,
        prev: 9.5,
        pctChg: 5.26,
        turnoverYi: 1,
        vMult: 1,
        ma5: 9.8,
        ma10: 9.8,
        ma20: 9.8,
        ma60: 9.8,
        bollU: 10.5,
        bollL: 9.1,
        dif: 0,
        dea: 0,
        macd: 0,
      },
      {
        iso: "2026-12-07",
        o: 10.1,
        h: 11.2,
        l: 10.0,
        c: 10.9,
        prev: 10.0,
        pctChg: 9.0,
        turnoverYi: 2,
        vMult: 1.5,
        ma5: 10.4,
        ma10: 10.1,
        ma20: 10.0,
        ma60: 9.9,
        bollU: 11.3,
        bollL: 9.0,
        dif: 0.1,
        dea: 0.05,
        macd: 0.1,
      },
    ]);
    expect(out.map((b) => b.iso)).toEqual(["2026-12-06", "2026-12-07"]);
    expect(out[1].c).toBe(10.9);
  });

  it("extracts HH:MM clock instead of slicing the year from YYYY-MM-DD HH:MM:SS", () => {
    expect(extractEtClockHHMM("2026-12-07 09:35:00")).toBe("09:35");
    expect(extractEtClockHHMM("14:40:12")).toBe("14:40");
    expect(extractEtClockHHMM("")).toBe("");
  });

  it("formats Chinese K-line status badges without vendor or tech jargon", () => {
    const forbidden = ["DuckDB", "Redis", "API", "JSON", "MeoZ", "Massive", "Polygon"];
    const badges = [
      formatKlineStatusBadge(makeKlineStub({ data_origin: "live", is_closed_final: false })),
      formatKlineStatusBadge(makeKlineStub({ data_origin: "live", is_closed_final: true })),
      formatKlineStatusBadge(makeKlineStub({ data_origin: "cached" })),
      formatKlineStatusBadge(makeKlineStub({ data_origin: "offline" })),
      formatKlineStatusBadge(makeKlineStub({ data_origin: "unavailable", bars: [] })),
      formatKlineStatusBadge(makeKlineStub(), true),
    ];
    expect(badges[0]).toEqual({ text: "盘中快照 · 14:35", tone: "live" });
    expect(badges[1]).toEqual({ text: "已收盘 · 12-07", tone: "closed" });
    expect(badges[2]).toEqual({ text: "缓存快照 · 12-07", tone: "warn" });
    expect(badges[3]).toEqual({ text: "离线行情 · 12-07", tone: "muted" });
    expect(badges[4]).toEqual({ text: "暂无行情", tone: "warn" });
    expect(badges[5]).toEqual({ text: "更新失败", tone: "warn" });
    for (const b of badges) {
      for (const word of forbidden) {
        expect(b.text).not.toContain(word);
      }
    }
  });

  it("aligns offset-aware and offset-free NY wall-clock intraday timestamps in normalizeUsBarsForChart", () => {
    // 2026-12-07 09:35 EST is 14:35 UTC; 2026-07-06 09:35 EDT is 13:35 UTC
    const winterBars = normalizeUsBarsForChart(
      [
        { timestamp: "2026-12-07 09:35:00", open: 140, high: 141, low: 139.5, close: 140.5, volume: 100 },
        { timestamp: "2026-12-07T14:35:00Z", open: 140, high: 141.5, low: 139.5, close: 141, volume: 200 },
      ],
      "intraday"
    );
    expect(winterBars).toHaveLength(1);
    expect(winterBars[0].close).toBe(141);

    const summerBars = normalizeUsBarsForChart(
      [
        { timestamp: "2026-07-06 09:35:00", open: 120, high: 121, low: 119.5, close: 120.2, volume: 100 },
        { timestamp: "2026-07-06T13:35:00Z", open: 120, high: 122, low: 119.5, close: 121.8, volume: 300 },
      ],
      "intraday"
    );
    expect(summerBars).toHaveLength(1);
    expect(summerBars[0].close).toBe(121.8);
  });

  it("keeps A-share intraday selected and exits daily price picking", () => {
    useTerminalStore.getState().setKlinePeriod("week");
    expect(useTerminalStore.getState().klinePeriod).toBe("week");
    useTerminalStore.getState().setPickMode("trig");
    useTerminalStore.getState().setKlinePeriod("intraday");
    expect(useTerminalStore.getState().klinePeriod).toBe("intraday");
    expect(useTerminalStore.getState().pickMode).toBeNull();
    useTerminalStore.getState().setKlinePeriod("day");
  });
});

describe("图表周期与缺失数据", () => {
  it("主图和快览共用周期名称，分时沿用当日口径", () => {
    expect(periodWords("week")).toMatchObject({
      open: "本周开",
      previous: "上周收",
      amount: "周成交额",
      change: "周",
    });
    expect(periodWords("month")).toMatchObject({
      open: "本月开",
      previous: "上月收",
      amount: "月成交额",
      change: "月",
    });
    expect(periodWords("intraday")).toEqual(periodWords("day"));
  });
  it("不把前收缺失显示成涨跌持平，区分未收到的成交额和真实零成交", () => {
    const { quote } = makeKlineStub();
    expect(quoteChange({ ...quote, prevClose: 0 })).toBeNull();
    expect(quoteChange({ ...quote, pctChg: 0 })).toBe(0);
    expect(observedAmount({ ...quote, turnoverYi: 0 })).toBe(0);
    expect(observedAmount({ ...quote, turnoverKnown: false, turnoverYi: 0 })).toBeUndefined();
  });
});
