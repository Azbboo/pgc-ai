import { describe, expect, it } from "vitest";
import type { MainlineCompareItem } from "@/lib/sectorResonanceApi";
import { discoveryFilters } from "@/lib/decisionSource";
import { readTheme } from "../discoveryRoute";
import { minuteAxis, minuteRows, minuteShifts, minuteValues } from "../minuteModel";

describe("板块分时按实际时点对齐", () => {
  const stamps = ["09:30", "09:31", "09:32", "09:35", "11:30", "13:00"];
  const rows = minuteRows(
    [
      [0, 1, null, 2, 3, 5],
      [0, -1, -3, -4, -6, -10],
    ].map(
      (series, i) =>
        ({
          sector_code: String(i),
          sector_name: "板块" + i,
          intraday_curve: series.map((pct_chg, j) => ({ time: stamps[j], pct_chg })),
        }) as MainlineCompareItem
    )
  );
  it("保留平盘、单股缺失及午休断点", () => {
    const axis = minuteAxis(stamps);
    expect(minuteValues(axis, rows[0].points).slice(0, 6)).toEqual([0, 1, null, null, null, 2]);
    expect(axis.slice(-3)).toEqual(["11:30", "", "13:00"]);
    expect(minuteValues(axis, rows[1].points).slice(-3)).toEqual([-6, null, -10]);
    expect(minuteAxis([])).toEqual([]);
  });
  it("轮动不跨缺口，也不从午前连到午后", () => {
    const shifts = minuteShifts(stamps, rows);
    expect(shifts).toHaveLength(1);
    expect(shifts[0]).toMatchObject({
      start: "09:30",
      time: "09:31",
      gained: { diff: 1 },
      lost: { diff: -1 },
    });
  });
  it("从时间轴到研究和交易计划保留真实选中时点", () => {
    const p = new URLSearchParams({ horizon: "intraday", at: "11:30" });
    expect(readTheme(p)).toMatchObject({ horizon: "intraday", stamp: "11:30" });
    expect(discoveryFilters("theme", p)).toEqual({ horizon: "intraday", at: "11:30" });
    for (const time of ["09:29", "10:99", "11:31", "12:03", "13:60", "15:01", "14:15:30"]) {
      p.set("at", time);
      expect(readTheme(p).stamp).toBe("");
      expect(discoveryFilters("theme", p)).toEqual({ horizon: "intraday" });
    }
    p.set("horizon", "10");
    p.set("at", "13:00");
    expect(discoveryFilters("theme", p)).toEqual({ horizon: "10" });
  });
});
