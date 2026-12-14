import { describe, expect, it } from "vitest";
import type { ThemeRadarItem } from "@/types/terminal";
import { buildThemeQuadrantLayout } from "../themeQuadrantLayout";

const row: ThemeRadarItem = {
  theme_name: "样本", theme_symbol: "X", pct_chg: 1.5, main_net_yi: 0,
  zt_count: 0, cum_5d_pct: 0, strength: null, chg_speed: null, amount_yi: null,
};

function layout(fields: Partial<ThemeRadarItem> = {}, yMetric: "net" | "pct" = "net") {
  return buildThemeQuadrantLayout({
    sample: [{ ...row, ...fields }], yMetric, selectedSym: "X", isLarge: false,
  });
}

describe("dated theme axes", () => {
  it("never estimates missing five-day changes or counts", () => {
    for (const cum_5d_pct of [undefined, null, NaN, Infinity]) {
      expect(layout({ cum_5d_pct }).nodes).toEqual([]);
    }
    expect(layout({ zt_count: null }).nodes).toEqual([]);
    expect(layout({ zt_count: -1 }).nodes).toEqual([]);
    expect(layout({ main_net_yi: null }).nodes).toEqual([]);
  });

  it("keeps measured zero and allows an independently observed percentage", () => {
    expect(layout().nodes[0]).toMatchObject({ xv: 0, yv: 0 });
    expect(layout({ main_net_yi: null }, "pct").nodes[0]).toMatchObject({ xv: 0, yv: 1.5 });
    expect(layout({ pct_chg: null }, "pct").nodes).toHaveLength(0);
  });
});
