import { describe, expect, it } from "vitest";
import { locateInChain, profileRows } from "../strikeLocation";

const ladder = Array.from({ length: 51 }, (_, i) => ({ strike: 90 + i, isAtm: i === 10 }));
describe("行权价定位", () => {
  it("从距现价最近的行权价开始，图中高价在上，不挤占读数", () => {
    const rows = profileRows(ladder, 100.01, 380);
    expect(rows).toHaveLength(14);
    expect(rows.map((r) => r.strike)).toEqual(Array.from({ length: 14 }, (_, i) => 107 - i));
    expect(profileRows(ladder, 100, 156)).toHaveLength(7);
    expect(ladder[0].strike).toBe(90);
  });

  it("缺少正股价格或无效行权价不会伪造平值", () => {
    expect(profileRows(ladder, 0, 240)).toEqual([]);
    expect(profileRows([{ strike: Number.NaN }, { strike: -1 }], 100, 240)).toEqual([]);
  });

  it("只在定位到范围外时临时显示完整合约表，不删除档位", () => {
    expect(locateInChain(ladder, "5", 106)).toEqual({ rows: ladder, extended: true });
    for (const n of [null, 100, 105, 900]) {
      expect(locateInChain(ladder, "5", n)).toEqual({ rows: ladder.slice(5, 16), extended: false });
    }
  });
});
