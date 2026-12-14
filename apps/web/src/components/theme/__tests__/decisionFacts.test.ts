import { describe, expect, it } from "vitest";
import type { MainlinesComparePayload } from "@/lib/sectorResonanceApi";
import { decisionUrl, gateStatus } from "../decisionFacts";
import { rotationShifts } from "../rotationShifts";
import { reviewMetric } from "@/lib/reviewMetric";

describe("板块研究口径", () => {
  it("distinguishes missing from failed conditions and genuine flat days", () => {
    const item = { condition: "五日资金净流入", actual: "未知" };
    expect(gateStatus([{ ...item, state: "unknown" }])).toBe("待补资料");
    expect(
      gateStatus([
        { ...item, state: "miss" },
        { ...item, state: "unknown" },
      ])
    ).toBe("未入选");
    expect(gateStatus([{ ...item, state: "pass" }])).toBe("符合条件");
    expect(reviewMetric(null, 2, "%")).toBe("待补");
    expect(reviewMetric(0, 2, "%")).toBe("0.00%");
    expect(reviewMetric(Number.NaN)).toBe("待补");
    expect(decisionUrl({ trade_date: "2026-12-04", level: "INDUSTRY", sector_code: "IND:元器件" })).toContain(
      "sector_code=IND%3A"
    );
  });
  it("shows only opposite changes on the same two dates", () => {
    const dates = ["2026-12-01", "2026-12-02", "2026-12-03"];
    const sample = {
      dates,
      mainlines: [
        [2, 3, 4],
        [4, 3, null],
        [2, 2, 2],
      ].map((values, index) => ({
        sector_code: String(index),
        sector_name: String(index),
        observations: values.map((share, i) => (share === null ? null : { day: dates[i], share })),
      })),
    } as MainlinesComparePayload;
    const moves = rotationShifts(sample);
    expect(moves).toHaveLength(1);
    expect(moves[0].day).toBe(dates[1]);
    expect(moves[0].gained.diff).toBe(1);
    expect(moves[0].lost.code).toBe("1");
  });
});
