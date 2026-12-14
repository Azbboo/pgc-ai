import { describe, it, expect } from "vitest";
import { checkWindows } from "../checkWindows";

describe("离席核对区间", () => {
  it("相邻且同一状态才合并，开盘和午休边界保留", () => {
    expect(
      checkWindows(
        [
          [12, 20],
          [20, 30],
          [30, 40],
          [130, 140],
          [140, 148],
        ],
        "01111"
      )
    ).toEqual([
      { from: 12, until: 20, seen: false, slots: 1 },
      { from: 20, until: 40, seen: true, slots: 2 },
      { from: 130, until: 148, seen: true, slots: 2 },
    ]);
  });
  it("缺明细的旧记录和边界不完整的记录不推断区间", () => {
    expect(checkWindows(undefined, undefined)).toEqual([]);
    expect(checkWindows([[3, 5]], "")).toEqual([]);
    expect(
      checkWindows(
        [
          [3, 5],
          [4, 6],
        ],
        "10"
      )
    ).toEqual([]);
    expect(checkWindows([[3, 2]], "1")).toEqual([]);
    expect(checkWindows([[3, 4]], "拆")).toEqual([]);
    expect(checkWindows([[3, NaN]], "0")).toEqual([]);
  });
});
