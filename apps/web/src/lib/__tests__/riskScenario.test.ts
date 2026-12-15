import { describe, expect, it } from "vitest";
import {
  compareScenario,
  formatWeight,
  defaultScenario,
  payoff,
  sizeScenario,
  validBasis,
} from "../riskScenario";
import { activePoolItem, poolLevels } from "../researchPoolLevels";
import type { ResearchPoolItem } from "@/types/screener";

const item = {
  ai_summary: { price: 1505.53 },
  symbol: "600519.SH",
  pool_id: "p",
  plan_status: "WATCH",
  lifecycle_stage: "WATCHING",
  ai_grade: "A",
  strike_low: 1460.33,
  strike_high: 1497.4,
  stop_price: 1380.01,
  target_price: 1746.41,
  trailing_stop: 1448.65,
  tp1_price: 1656.08,
} as ResearchPoolItem;
const budget = { capitalWan: 50, riskPct: 2 };

describe("待买预案、价位标尺和沙盘", () => {
  it("按相同的区间上沿、最新防守和第一目标计算，每股差额保持分位精度", () => {
    const lines = poolLevels(item)!;
    expect(lines).toMatchObject({ trig: 1497.4, stop: 1448.65, target: 1656.08, canTrack: true });
    expect(defaultScenario(item, 1505.53)).toMatchObject(lines);
    const sizing = sizeScenario(lines, budget)!;
    expect(sizing.ratio.toFixed(2)).toBe("3.25");
    expect(sizing).toMatchObject({ shares: 200, cost: 299480, loss: 9750, profit: 31736, limit: 10000 });
  });
  it("不将未采纳或已结束的观察带入新计划", () => {
    for (const plan_status of ["AI_PENDING", "AI_ARCHIVED"] as const) {
      const record = { ...item, plan_status };
      expect(poolLevels(record)).toBeNull();
      expect(defaultScenario(record, 10)).toMatchObject({ poolId: null, trig: 10, stop: 9.4, target: 11.5 });
    }
    for (const lifecycle_stage of ["EXITED", "ELIMINATED"] as const) {
      const record = { ...item, lifecycle_stage };
      expect(activePoolItem(record)).toBe(false);
      expect(poolLevels(record)?.canTrack).toBe(false);
    }
    expect(poolLevels({ ...item, trailing_stop: 1550 })?.canTrack).toBe(false);
    expect(poolLevels({ ...item, strike_low: 1600 })).toBeNull();
    expect(poolLevels({ ...item, trailing_stop: 0, tp1_price: 0 })).toMatchObject({
      stop: 1380.01,
      target: 1746.41,
    });
  });
  it("原值交叉时保留原始价位，需重新核对后才能同步", () => {
    for (const patch of [{ trailing_stop: 1460.33 }, { trailing_stop: 1480 }, { tp1_price: 1497.4 }]) {
      const invalid = { ...item, ...patch };
      const levels = poolLevels(invalid)!;
      expect(levels.conflict).toBeTruthy();
      expect(levels.canTrack).toBe(false);
      expect(defaultScenario(invalid, 1505.53)).toMatchObject(levels);
    }
  });
  it("一分钱的差额不会多算一手，不突破资金或限亏额", () => {
    const lines = { trig: 10.01, stop: 10, target: 10.03 };
    expect(sizeScenario(lines, { capitalWan: 1, riskPct: 0.01 })).toMatchObject({
      shares: 100,
      ratio: 2,
      loss: 1,
    });
    expect(sizeScenario(lines, { capitalWan: 1, riskPct: 2 })).toMatchObject({ shares: 900, cost: 9009 });
    expect(sizeScenario(lines, { capitalWan: 0.1, riskPct: 1 })?.shares).toBe(0);
  });
  it("清空数字、负数、反向价位或精度超出两位时拒绝试算", () => {
    const v = { trig: 12, stop: 11, target: 14 };
    for (const key of ["trig", "stop", "target"] as const)
      for (const value of [0, -1, NaN, Infinity, 1e12, 10.005]) {
        const lines = { ...v, [key]: value };
        expect(validBasis(lines)).toBe(false);
        expect(sizeScenario(lines, budget)).toBeNull();
      }
    for (const stop of [12, 13]) expect(payoff({ ...v, stop })).toBeNull();
    for (const riskPct of [0, -1, 101, NaN]) expect(sizeScenario(v, { ...budget, riskPct })).toBeNull();
    expect(payoff(defaultScenario(undefined, 0))).toBeNull();
  });
});

describe("checking the impact of a planned replacement", () => {
  const slots = [
    { slot_idx: 0, symbol: "A", planned_pct: 76.3 },
    { slot_idx: 1, symbol: "B", planned_pct: 31.4 },
    { slot_idx: 2, symbol: "", planned_pct: 100 },
    { slot_idx: 3, symbol: "C", planned_pct: NaN },
  ];
  it("counts other active plans only and handles a personal zero ceiling", () => {
    expect(compareScenario(23.7, 23.7, slots, 1)).toEqual({ total: 100, warning: "" });
    expect(compareScenario(60, 25, slots, 0).warning).toMatch(/单只上限 25%$/);
    expect(compareScenario(60, 25, slots, 1).warning).toContain("136.3%");
    expect(compareScenario(0.05, 0, slots, 0).warning).toContain("上限 0%");
    expect(compareScenario(5, undefined, slots, 0).warning).toContain("暂时无法核对");
    expect(formatWeight(0.04)).toEqual("<0.1%");
    expect(formatWeight(0)).toBe("0.0%");
  });
});
