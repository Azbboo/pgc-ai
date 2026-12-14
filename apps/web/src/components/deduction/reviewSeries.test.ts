import { describe, expect, it } from "vitest";
import type { EmotionCycleBar } from "@/types/terminal";
import { reviewDescription, reviewSeries } from "./reviewSeries";

const days = [
  {
    iso: "2026-12-01",
    temp: null,
    up_count: 2700,
    down_count: 2100,
    zt_count: null,
    dt_count: null,
    turnover_yi: null,
  },
  { iso: "2026-12-02", temp: 0, up_count: 0, down_count: 5200, zt_count: 0, dt_count: 30, turnover_yi: 8000 },
  {
    iso: "2026-12-03",
    temp: 54,
    up_count: null,
    down_count: 3000,
    zt_count: 20,
    dt_count: 0,
    turnover_yi: 9234,
  },
] as EmotionCycleBar[];

describe("复盘日趋势", () => {
  it("温度和涨跌家数分别标注覆盖，缺项与实测零值分开", () => {
    expect(reviewSeries(days, "breadth")).toMatchObject({
      temp: [null, 0, 54],
      days: 2,
      coverage: 2,
      up: [2700, 0, null],
      down: [-2100, -5200, -3000],
    });
    expect(reviewSeries(days, "limit")).toMatchObject({
      coverage: 2,
      up: [null, 0, 20],
      down: [null, -30, 0],
    });
    expect(reviewSeries(days, "amount")).toMatchObject({ coverage: 2, up: [null, 8000, 9234], down: null });
    expect(reviewSeries(days.slice(0, 1), "amount").empty).toBe(true);
  });
  it("日期选项可读真实家数和金额，拒绝坏数据", () => {
    expect(reviewDescription(days, "limit")[1]).toContain("跌停 30家");
    expect(reviewDescription(days, "amount")[0]).toContain("成交额待补");
    const [label] = reviewDescription([{ ...days[1], temp: Infinity, zt_count: NaN, dt_count: -3 }], "limit");
    expect(label).not.toMatch(/NaN|Infinity|-3/);
  });
});
