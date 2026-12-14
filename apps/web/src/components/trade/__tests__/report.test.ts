import { describe, it, expect } from "vitest";
import type { Fill, Journal } from "../journal";
import { executionContrast, periodReport, reportDays, windowFor } from "../periodReport";

const buy = {
  seq: 1,
  symbol: "600519.SH",
  name: "样本",
  side: "buy",
  at: "2024-12-30T09:35",
  quantity: 100,
  price: 10,
  fee: null,
  realized: null,
  discipline: "planned",
  thesis: "valid",
} as Fill;
const sell = {
  ...buy,
  seq: 2,
  at: "2025-01-03T10:00",
  side: "sell",
  fee: 1,
  price: 12,
  realized: 199,
  discipline: "unplanned",
  thesis: "invalid",
  mistake: "timing",
} as Fill;
const journal: Journal = {
  account: "actual",
  revision: 2,
  as_of: null,
  plans: [],
  positions: [],
  cost: 0,
  realized: 199,
  unrealized: 0,
  fees_missing: 1,
  fills: [buy, sell],
  daily: {
    "2025-01-03": {
      day: "2025-01-03",
      complete: true,
      unplanned: false,
      reason: "",
      reflection: "",
      tomorrow: "",
    },
  },
};
describe("回看个人决策", () => {
  it("uses Monday in Shanghai and respects leap months and cross-year windows", () => {
    expect(windowFor("2025-01-05", "week")).toEqual({ start: "2024-12-30", end: "2025-01-05" });
    expect(windowFor("2024-02-06", "month").end).toBe("2024-02-29");
    expect(windowFor("2025-12-09", "quarter")).toEqual({ start: "2025-10-01", end: "2025-12-31" });
    expect(reportDays(journal, "year", "2026-01-03")).toEqual(["2026-01-01", "2025-01-01", "2024-01-01"]);
  });
  it("keeps profitable mistakes and earlier fee gaps visible without implying portfolio returns", () => {
    const r = periodReport(journal, "month", "2025-01-11");
    expect(r.rows).toEqual([sell]);
    expect(r.cases).toEqual([sell]);
    expect(r.completed).toBe(1);
    expect(r.realized).toBe(199);
    expect(r.unknownFee).toBe(1);
    expect(r.discipline.unplanned).toBe(1);
    expect(r.thesis.invalid).toBe(1);
    expect(r.covered).toBe(1);
    expect(periodReport(journal, "month", "2024-12-11").completed).toBe(0);
    expect(periodReport(journal, "month", "2024-12-11").realized).toBeNull();
  });
  it("不将成交后保存或同一分钟的版本归为事前计划", () => {
    const withVersion = (saved_at: string): Fill => ({
      ...sell,
      plan: "slot:1",
      plan_version: "ref",
      plan_snapshot: {
        id: "slot:1",
        symbol: sell.symbol,
        source: "核心计划",
        goal: "等待",
        version: "ref",
        saved_at,
      },
    });
    const summarize = (time: string) =>
      periodReport({ ...journal, fills: [buy, withVersion(time)] }, "month", "2025-01-01");
    expect(summarize("2025-01-03T09:59:59+08:00")).toMatchObject({ planned: 1, later: 0, uncertain: 0 });
    expect(summarize("2025-01-03T10:00:52+08:00")).toMatchObject({ planned: 0, later: 0, uncertain: 1 });
    const after = summarize("2025-01-03T12:01:00+08:00");
    expect(after).toMatchObject({ planned: 0, later: 1, uncertain: 0, realized: 199 });
    expect(after.contexts[0].label).toBe("成交后保存");
  });
  it("separates close-price effects from fees for both sides", () => {
    expect(executionContrast(buy, 11, "2")).toEqual({ gross: -100, net: null });
    expect(executionContrast(sell, 13, "")).toEqual({ gross: 100, net: null });
    expect(executionContrast(sell, 13, "5")).toEqual({ gross: 100, net: 96 });
    expect(executionContrast(sell, 0, "5")).toBeNull();
    expect(executionContrast(sell, 12, "-1")?.net).toBeNull();
  });
});
