import { describe, expect, it } from "vitest";
import { normalizeUsBarsForChart } from "@/lib/usOptionsHelpers";
import { chartStamp } from "../BarInspection";
import { flowStatus } from "../flowStatus";

describe("美股图表和事件时点", () => {
  it("日线使用交易日，分时按美东夏令和冬令时间读数", () => {
    const bar = { timestamp: "2026-12-04", open: 140, low: 139, close: 141, high: 143, volume: 50 };
    expect(chartStamp(normalizeUsBarsForChart([bar], "day")[0])).toBe("2026-12-04");
    const ticks = ["2026-07-16T13:31:00Z", "2026-12-04T14:32:00Z"].map((timestamp) => ({
      ...bar,
      timestamp,
    }));
    expect(normalizeUsBarsForChart(ticks, "intraday").map(chartStamp)).toEqual([
      "2026-07-16 09:31",
      "2026-12-04 09:32",
    ]);
  });
  it("异动按最近事件标记时效，缺记录、过期或无时区不能显示实时", () => {
    const now = Date.parse("2026-12-04T14:35:00Z");
    const ev = { ts: "2026-12-04T14:34:00Z", is_delayed: false, source_mode: "advanced_live" };
    const old = { ...ev, ts: "2026-12-04T09:00:00-05:00" };
    expect(flowStatus([], now)).toBe("暂无异动");
    expect(flowStatus([old, ev], now)).toContain("09:34");
    expect(flowStatus([ev, old], now)).toContain("实时");
    expect(flowStatus([old], now)).toContain("历史");
    expect(flowStatus([{ ...ev, ts: "2026-12-04 09:34" }], now)).toContain("待核");
  });
});
