import { describe, expect, it } from "vitest";
import type { SectorConstituentItem, SectorResonanceItem } from "@/lib/sectorResonanceApi";
import { nextOffset, signedFlow, sortStocks, stageName, stockMeasure } from "../themeDiscovery";

const stock = (data: Partial<SectorConstituentItem>) => data as SectorConstituentItem;

describe("主线雷达的样本边界", () => {
  it("行情不足时不展示正式主线，观察中与轮动走强分开", () => {
    const row = { history_count: 20, lifecycle_stage: "FERMENTING" } as SectorResonanceItem;
    expect(stageName(row)).toBe("样本不足");
    expect(stageName({ ...row, history_count: 30 })).toBe("正式主线");
    const normal = { ...row, history_count: 30, lifecycle_stage: "NEUTRAL" as const };
    expect(stageName({ ...normal, discovery_tracks: [] })).toBe("观察中");
    expect(stageName({ ...normal, discovery_tracks: ["rotation"] })).toBe("轮动走强");
  });

  it("下一页从实际已返回数量起算，旧版本和空页均停止", () => {
    expect(nextOffset({ offset: 0, has_more: true }, 100)).toBe(100);
    expect(nextOffset({ offset: 100, has_more: false }, 70)).toBeUndefined();
    expect(nextOffset({}, 80)).toBeUndefined();
    expect(nextOffset({ offset: 100, has_more: true }, 0)).toBeUndefined();
  });

  it("无数据不当作零，两种排序都在最后", () => {
    const a = stock({ symbol: "a", mf_net_yi: 0, has_mf: true });
    const b = stock({ symbol: "b", mf_net_yi: 0, has_mf: false });
    const c = stock({ symbol: "c", mf_net_yi: -1, has_mf: true });
    expect(sortStocks([a, b, c], "mf_net_yi", true)).toEqual([c, a, b]);
    expect(sortStocks([a, b, c], "mf_net_yi", false)).toEqual([a, c, b]);
    expect(signedFlow(stockMeasure(a, "mf_net_yi"))).toBe("0.00亿");
    expect(signedFlow(stockMeasure(b, "mf_net_yi"))).toBe("—");
    expect(stockMeasure(stock({ ret_5d_pct: 2, has_ret_5d: false }), "ret_5d_pct")).toBeUndefined();
  });
});
