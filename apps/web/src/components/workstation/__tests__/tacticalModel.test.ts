import { describe, expect, it } from "vitest";
import { planError } from "@/components/trade/planModel";
import type { ResearchPoolItem } from "@/types/screener";
import type { UniversalKlineBar } from "@/types/terminal";
import {
  applyDragToLevels,
  buildDraftTactical,
  computeTacticalMetrics,
  draftToPlanTerms,
  projectBandRects,
  type TacticalLevels,
} from "../tacticalModel";

const symbol = "600410.SH";
const levels = { low: 98, high: 102, stop: 95, target: 115 };
const measure = (prices: TacticalLevels, livePrice: number | null = 100) =>
  computeTacticalMetrics({ source: "plan", sourceLabel: "实盘预案", levels: prices, livePrice });
const bar = (l: number, c = 100) => ({ c, l }) as UniversalKlineBar;

describe("盈亏比卡尺", () => {
  it("以入场带中点为基准，区间包含边界，距离保留正负号", () => {
    expect(measure(levels)).toEqual({
      valid: true,
      entryAnchor: 100,
      inEntryZone: true,
      distPct: 0,
      rewardPct: 15,
      riskPct: 5,
      rr: 3,
      rrGrade: "high",
    });
    for (const live of [98, 102]) expect(measure(levels, live).inEntryZone).toBe(true);
    expect(measure(levels, 97)).toMatchObject({ distPct: -3, inEntryZone: false });
    expect(measure(levels, 104)).toMatchObject({ distPct: 4, inEntryZone: false });
  });
  it.each([
    [110, 2, "high"],
    [109, 1.8, "mid"],
    [106, 1.2, "mid"],
    [105, 1, "low"],
  ] as const)("目标 %s 的分级", (target, rr, rrGrade) => {
    expect(measure({ ...levels, target })).toMatchObject({ rr, rrGrade });
  });
  it("单边价位优先于持仓均价，不把单边误判为区间", () => {
    for (const prices of [{ low: 100, cost: 90 }, { high: 100 }, { cost: 100 }, { low: NaN, high: 100 }])
      expect(measure(prices)).toMatchObject({ entryAnchor: 100, inEntryZone: false, rr: null });
    expect(measure({ low: 100, high: 100 })).toMatchObject({ entryAnchor: 100, inEntryZone: true });
    expect(measure({ low: 105, high: 100 })).toMatchObject({ valid: false, inEntryZone: false });
  });
  it("零风险、止损倒挂、极小风险及缺少目标均不计算盈亏比", () => {
    for (const stop of [0, -1, 100, 101, 99.99999, NaN, Infinity, undefined])
      expect(measure({ low: 100, high: 100, stop, target: 110 })).toMatchObject({
        rr: null,
        rrGrade: "none",
      });
    for (const target of [0, 99, 100, NaN, Infinity, undefined])
      expect(measure({ ...levels, target })).toMatchObject({ rewardPct: null, rr: null });
  });
  it("无行情时仍能读预案，所有异常分母和溢出均返回空读数", () => {
    for (const value of [null, 0, -1, NaN, Infinity]) {
      expect(measure(levels, value)).toMatchObject({ distPct: null, inEntryZone: false, rr: 3 });
      expect(measure({ cost: value ?? undefined })).toMatchObject({
        valid: false,
        entryAnchor: null,
        rr: null,
      });
    }
    const huge = Number.MAX_VALUE;
    expect(measure({ high: huge, low: huge }).entryAnchor).toBe(huge);
    expect(measure({ low: Number.MIN_VALUE, target: huge }, huge)).toMatchObject({
      distPct: null,
      rewardPct: null,
      rr: null,
    });
  });
});

describe("落子推演", () => {
  it("复用在跟待买预案的移动止损与首目标，忽略已退出或冲突的价位", () => {
    const pool = {
      symbol,
      ai_grade: "A",
      ai_summary: { price: 100 },
      strike_low: 98,
      strike_high: 102,
      stop_price: 90,
      trailing_stop: 95,
      target_price: 130,
      tp1_price: 115,
    } as ResearchPoolItem;
    expect(buildDraftTactical([], null, pool)).toEqual(levels);
    expect(buildDraftTactical([], null, { ...pool, plan_status: "ARCHIVED" })).toBeNull();
    expect(buildDraftTactical([], null, { ...pool, trailing_stop: 99 })).toBeNull();
  });
  it("仅取最近十根的低点，并限定摆动止损范围", () => {
    const bars = [bar(50), bar(92.128), ...Array.from({ length: 9 }, () => bar(99))];
    expect(buildDraftTactical(bars, null)).toEqual({ low: 99, high: 100, stop: 92.13, target: 115 });
    expect(buildDraftTactical([bar(88)], 100)?.stop).toBe(88);
    for (const low of [87.99, 98.5, 99, NaN]) expect(buildDraftTactical([bar(low)], 100)?.stop).toBe(94);
  });
  it("优先最新价，缺失时取末根收盘，无法定价就不生成", () => {
    expect(buildDraftTactical([bar(1)], 20)).toEqual({ low: 19.8, high: 20, stop: 18.8, target: 23 });
    expect(buildDraftTactical([bar(1)], Infinity)?.high).toBe(100);
    for (const price of [null, 0, -1, Infinity, NaN, 0.01]) expect(buildDraftTactical([], price)).toBeNull();
    expect(buildDraftTactical([bar(0, NaN)], null)).toBeNull();
    for (const price of [0.02, 0.05, 0.45, 1.12, 7.91]) {
      const { low, high, stop, target } = buildDraftTactical([], price)!;
      expect(stop > 0 && stop < low && low <= high && high < target).toBe(true);
    }
  });
  it("拖动不修改来源，单点入场联动两条边界，忽略无效手柄和价格", () => {
    for (const key of Object.keys(levels)) {
      expect(applyDragToLevels(levels, key, 103)).toEqual({ ...levels, [key]: 103 });
    }
    for (const id of ["entry", "high"])
      expect(applyDragToLevels({ low: 5, high: 5 }, id, 6)).toEqual({ low: 6, high: 6 });
    expect(applyDragToLevels(levels, "cost", 5)).toBe(levels);
    for (const price of [-1, 0, NaN, Infinity]) expect(applyDragToLevels(levels, "high", price)).toBe(levels);
    expect(levels.high).toBe(102);
  });
  it("首情景预填可保存价位，文字由本人填写", () => {
    const terms = draftToPlanTerms(symbol, levels);
    expect(terms.scenarios[0]).toMatchObject({ ...levels, conditions: [""], response: "" });
    expect(terms.symbol).toBe(symbol);
    expect(planError(terms)).toBeTruthy();
    terms.goal = "观察回调";
    terms.invalidation = "跌破前低";
    Object.assign(terms.scenarios[0], { conditions: ["缩量"], response: "继续观察" });
    expect(planError(terms)).toBe("");
  });
});

describe("三色带投影", () => {
  const project = (price: number) => 110 - price;
  it("裁剪跨边界价位，不延伸至副图", () => {
    expect(projectBandRects(levels, project, 14)).toEqual({
      profitBand: { top: 0, height: 8 },
      entryBand: { top: 8, height: 4 },
      stopBand: { top: 12, height: 2 },
    });
    expect(projectBandRects({ cost: 100, target: 120, stop: 80 }, project, 20)).toEqual({
      profitBand: { top: 0, height: 10 },
      entryBand: null,
      stopBand: { top: 10, height: 10 },
    });
  });
  it("可见窄入场带保持三像素，屏外或不足两像素的残片隐藏", () => {
    expect(projectBandRects({ low: 109.9, high: 110 }, project, 20).entryBand).toEqual({ top: 0, height: 3 });
    expect(projectBandRects({ low: 90, high: 91 }, project, 20).entryBand).toEqual({ top: 17, height: 3 });
    expect(projectBandRects(levels, project, 13).stopBand).toBeNull();
    expect(projectBandRects({ low: 80, high: 84 }, project, 20).entryBand).toBeNull();
    expect(projectBandRects({ high: 120, target: 140 }, project, 20).profitBand).toBeNull();
  });
  it("拒绝错误价位、不可投影价格和无效高度", () => {
    const none = { profitBand: null, entryBand: null, stopBand: null };
    for (const n of [NaN, Infinity, -1, 0]) {
      expect(projectBandRects(levels, project, n)).toEqual(none);
      if (!Number.isFinite(n)) expect(projectBandRects(levels, () => n, 12)).toEqual(none);
    }
    expect(projectBandRects(levels, () => null, 30)).toEqual(none);
    expect(projectBandRects({ low: 100, high: 100, stop: 101, target: 95 }, project, 40)).toEqual(none);
  });
});
