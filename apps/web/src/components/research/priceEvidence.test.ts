import { describe, expect, it } from "vitest";
import { nextSession } from "@/lib/domesticSession";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/market";
import { changeThrough, dailyEvidence, movementAfter, quoteEvidence } from "./priceEvidence";

function example() {
  return ["2026-09-30", "2026-10-08", "2026-10-09", "2026-10-12", "2026-10-13", "2026-10-14"].map(
    (time, i) => ({ time, close: i === 0 ? 100 : 51, referenceRatio: i === 1 ? 51 / 50 : 1 })
  );
}

describe("选中时点内的日线核验", () => {
  it("除权使用参考昨收，跨已确认的休市日累计，挡住之后才可见的结果", () => {
    const rows = example();
    expect(movementAfter(rows, 0, 1, 0)).toBeNull();
    expect(movementAfter(rows, 0, 1, 1)).toBeCloseTo(2);
    expect(movementAfter(rows, 0, 3, 2)).toBeNull();
    expect(movementAfter(rows, 0, 5, 5)).toBeCloseTo(2);
    expect(changeThrough(rows, 5)).toBeCloseTo(2);
    expect(changeThrough(rows, 3)).toBeNull();
    expect(movementAfter(rows, -1, 1, 2)).toBeNull();
  });
  it("中间缺价、缺整日、休市日或无参考价均中断观察", () => {
    for (const patch of [
      { close: 0 },
      { referenceRatio: 0 },
      { referenceRatio: Infinity },
      { time: "2026-10-01" },
      { time: "2026-10-08" },
    ]) {
      const rows = example();
      Object.assign(rows[2], patch);
      expect(movementAfter(rows, 0, 5, 5)).toBeNull();
      expect(changeThrough(rows, 5)).toBeNull();
    }
    const dates = example();
    dates.splice(2, 1);
    expect(movementAfter(dates, 0, 3, 4)).toBeNull();
  });
  it("最新研究引用需要足量成交和连续开市日", () => {
    let iso = "2026-10-08";
    const bars = Array.from({ length: 20 }, () => {
      const bar = { iso, c: 110, ma20: 100, hasTrades: true, referenceRatio: 1.01 } as UniversalKlineBar;
      iso = nextSession(iso)!;
      return bar;
    });
    expect(dailyEvidence(bars).momentum).toBeCloseTo((1.01 ** 5 - 1) * 100);
    expect(dailyEvidence(bars).gap).toBeCloseTo(10);
    expect(dailyEvidence(bars.slice(1)).gap).toBeNull();
    expect(dailyEvidence(bars.slice(-4)).momentum).toBeNull();
    bars[17].hasTrades = false;
    expect(dailyEvidence(bars)).toEqual({ gap: null, ma: null, momentum: null });
  });
});

it("按成交、交易日和实际快照标记判断行情能否引用", () => {
  const day = "2026-11-27";
  const bar = {
    iso: day,
    hasTrades: true,
    c: 21.5,
    turnoverYi: 1.51,
    turnoverKnown: true,
  } as UniversalKlineBar;
  const data = {
    name: "样本",
    code: "600410",
    period: "day",
    latest_trade_date: day,
    data_origin: "live",
    bars: [bar],
  } as UniversalKlineResponse;
  expect(quoteEvidence(data)).toContain("日线（未复权 · 盘中快照），价格 21.50，成交额 1.51 亿");
  expect(quoteEvidence({ ...data, is_closed_final: true })).toContain("已收盘");
  expect(quoteEvidence({ ...data, data_origin: "cached", is_closed_final: true })).toContain("缓存快照");
  expect(quoteEvidence({ ...data, bars: [{ ...bar, turnoverKnown: false }] })).not.toContain("成交额");
  expect(quoteEvidence({ ...data, latest_trade_date: "2026-11-26" })).toBe("");
  expect(quoteEvidence({ ...data, data_origin: "unavailable" })).toBe("");
  for (const change of [
    { c: NaN },
    { c: 0 },
    { hasTrades: false },
    { hasTrades: undefined },
    { iso: "2026-11-29" },
  ]) {
    expect(quoteEvidence({ ...data, latest_trade_date: null, bars: [{ ...bar, ...change }] })).toBe("");
  }
});
