import { describe, expect, it } from "vitest";
import { activePlanSymbols, canComparePlans, partitionCandidates, shanghaiDay } from "../auctionPlan";

describe("竞价计划内外", () => {
  it("以北京时间为准，历史快照、隐私模式和主动回看均不叠加当前计划", () => {
    const now = Date.parse("2026-11-22T16:00:00Z");
    expect(shanghaiDay(now)).toBe("2026-11-23");
    expect(canComparePlans("2026-11-23", false, false, now)).toBe(true);
    expect(canComparePlans("2026-11-23", false, true, now)).toBe(false);
    expect(canComparePlans("2026-11-23", true, false, now)).toBe(false);
    expect(canComparePlans("2026-11-22", false, false, now)).toBe(false);
  });
  it("合并核心盯盘与在跟计划，排除未确认、归档及结束状态", () => {
    const plans = activePlanSymbols(
      [
        { symbol: "A", lifecycle_stage: "HOLDING" },
        { symbol: "B", lifecycle_stage: "EXITED" },
        { symbol: "C", plan_status: "AI_PENDING" },
        { symbol: "D", plan_status: "AI_ARCHIVED" },
        { symbol: "E", lifecycle_stage: "ELIMINATED" },
      ],
      [{ symbol: "A" }, { symbol: "F" }]
    );
    expect([...plans]).toEqual(["A", "F"]);
    const rows = [{ symbol: "F" }, { symbol: "B" }, { symbol: "A" }];
    expect(partitionCandidates(rows, plans, "included")).toEqual({
      included: 2,
      outside: 1,
      rows: [rows[0], rows[2]],
    });
    expect(partitionCandidates(rows, plans, "outside").rows).toEqual([rows[1]]);
    expect(partitionCandidates(rows, plans, "both").rows).toEqual(rows);
  });
});
