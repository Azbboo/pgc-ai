import { describe, expect, it } from "vitest";
import type { SectorResonanceItem as Sector } from "@/lib/sectorResonanceApi";
import { mapLayout, valueOfSector } from "../SectorMap";

const rows = Array.from(
  { length: 40 },
  (_, i) =>
    ({
      sector_code: String(i),
      amount_yi: i,
      member_count: 40 - i,
    }) as Sector
);

describe("板块热力图", () => {
  it("已有数据的零值与未覆盖的主力净额分开显示", () => {
    const row = { ...rows[0], has_mf: true, mf_net_yi: 0 };
    expect(valueOfSector(row, "mf_net_yi")).toBe(0);
    expect(valueOfSector({ ...row, has_mf: false }, "mf_net_yi")).toBeNull();
    expect(valueOfSector({ ...row, avg_pct: NaN }, "avg_pct")).toBeNull();
  });

  it("按可视宽度截取最大的板块，切换指标独立排序，不改动输入", () => {
    const tiles = mapLayout(rows, "amount_yi", 820, 440);
    expect(tiles).toHaveLength(32);
    expect(tiles[0].row.amount_yi).toBe(39);
    const mobile = mapLayout(rows, "member_count", 360, 300);
    expect(mobile).toHaveLength(14);
    expect(mobile[0].row.member_count).toBe(40);
    expect(rows[0].sector_code).toBe("0");
    expect(mapLayout(rows, "member_count", 0, 400)).toEqual([]);
    expect(mapLayout([rows[0]], "amount_yi", 820, 440)).toEqual([]);
  });

  it("热区在可见范围内且互不覆盖", () => {
    const tiles = mapLayout(rows, "amount_yi", 620, 360);
    tiles.forEach((a, i) => {
      expect(a.left >= 0 && a.top >= 0 && a.left + a.width <= 620 && a.top + a.height <= 360).toBe(true);
      for (const b of tiles.slice(i + 1)) {
        expect(
          a.left + a.width <= b.left ||
            b.left + b.width <= a.left ||
            a.top + a.height <= b.top ||
            b.top + b.height <= a.top
        ).toBe(true);
      }
    });
  });
});
