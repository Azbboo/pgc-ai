import { describe, it, expect } from "vitest";
import type { ApiSignalReview } from "@pgc-ai/api-contract";
import { adjust, defaults, ratios, signalURL } from "./signalModel";

const sample: ApiSignalReview = {
  ...defaults,
  state: "ready",
  day: "2026-12-04",
  hit: 3,
  below: 1,
  missing: 8,
  missed: 2,
};

describe("当日信号核对", () => {
  it("不把缺行情的入选股当作未达标，也不把缺对照当零遗漏", () => {
    expect(ratios(sample)).toMatchObject({ rated: 4, hit: "75.0%", below: "25.0%", coverage: "60.0%" });
    expect(ratios({ ...sample, missed: null })).toMatchObject({ hit: "75.0%", coverage: "—" });
    expect(ratios({ ...sample, below: 0, hit: 0, missed: 0 })).toMatchObject({
      hit: "—",
      below: "—",
      coverage: "—",
    });
  });
  it("筛选或切换周期后从头加载，回到入选日不携带到期结果", () => {
    const prior = adjust({ ...defaults, group: "missed", strategy: "first_board" }, { offset: 24 });
    expect(signalURL(sample.day, prior)).toContain("group=missed&offset=24");
    expect(adjust(prior, { target: "five" })).toMatchObject({
      strategy: "first_board",
      group: "selected",
      offset: 0,
    });
    expect(adjust(prior, { horizon: 10 })).toMatchObject({ group: "selected", strategy: "", offset: 0 });
    const flat = adjust(prior, { band: 0 });
    expect(flat.group).toBe("selected");
    expect(signalURL(sample.day, flat)).toContain("band=0");
    expect(adjust(flat, { offset: 24 }).band).toBe(0);
    expect(adjust(flat, { group: "hit" }).band).toBeNull();
    expect(adjust(prior, { mode: "new" })).toMatchObject({
      mode: "new",
      group: "selected",
      strategy: "",
      offset: 0,
    });
  });
});
