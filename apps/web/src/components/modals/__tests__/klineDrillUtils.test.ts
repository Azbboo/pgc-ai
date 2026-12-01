import { describe, expect, it } from "vitest";
import type { UniversalKlineBar } from "@/types/market";
import {
  gradeTraderRank,
  isOneWordLimitDown,
  isOneWordLimitUp,
  syntheticTimeAt,
} from "../klineDrillUtils";

const sampleBar: UniversalKlineBar = {
  iso: "2026-11-28",
  o: 11.0,
  h: 11.0,
  l: 11.0,
  c: 11.0,
  prev: 10.0,
  pctChg: 10.0,
  turnoverYi: 1.5,
  vMult: 0.4,
  ma5: 10.2,
  ma10: 9.8,
  ma20: 9.4,
  ma60: 8.9,
  bollU: 11.2,
  bollL: 8.5,
  dif: 0.3,
  dea: 0.2,
  macd: 0.2,
};

describe("klineDrillUtils A-share T+1 drill rules", () => {
  it("detects one-word limit-up and limit-down boards accurately", () => {
    expect(isOneWordLimitUp(sampleBar, 10)).toBe(true);
    expect(isOneWordLimitDown(sampleBar, 10)).toBe(false);

    const limitDown: UniversalKlineBar = { ...sampleBar, pctChg: -10.0 };
    expect(isOneWordLimitDown(limitDown, 10)).toBe(true);
    expect(isOneWordLimitUp(limitDown, 10)).toBe(false);
  });

  it("grades trader performance across market regimes", () => {
    expect(gradeTraderRank(26, 22, 6).rank).toBe("S 级");
    expect(gradeTraderRank(-1, -18, 2).rank).toBe("A+ 级");
    expect(gradeTraderRank(5, 25, 4).rank).toBe("B+ 级");
    expect(gradeTraderRank(-15, -8, 18).rank).toBe("C 级");
  });

  it("generates deterministic monotonic blind-mode dates", () => {
    expect(syntheticTimeAt(0)).toBe("2021-01-04");
    expect(syntheticTimeAt(5)).toBe("2021-01-11");
  });
});
