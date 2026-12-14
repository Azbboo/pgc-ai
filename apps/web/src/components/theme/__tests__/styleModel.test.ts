import { describe, expect, it } from "vitest";
import type { ApiMarketStylePoint, ApiStyleGroup } from "@pgc-ai/api-contract";
import { activityMessage, byActivity, proportion, readings } from "../styleModel";

const point: ApiMarketStylePoint = {
  day: "2026-12-04",
  archived: true,
  published_at: null,
  size: 100,
  advancing: 27,
  declining: 65,
  tested: 88,
  above: 49,
  limit_up: 15,
  limit_down: 9,
  boards: 4,
  capitalization: { eligible: 0, groups: [] },
  turnover: { eligible: 0, groups: [] },
};

const first: ApiStyleGroup = {
  side: "high",
  size: 6,
  advancing: 2,
  tested: 4,
  above: 3,
  share: 60,
  prior_share: 50,
  flow_count: 5,
  flow: 0,
  flow_pct: null,
};
const last: ApiStyleGroup = { ...first, side: "low", share: 40, prior_share: 50, flow_count: 6, flow_pct: 4 };

describe("市场风格", () => {
  it("保留短线和较长周期背离及其分母", () => {
    expect(readings(point)).toMatchObject({
      broad: 27,
      today: "多数收跌",
      trendText: "过半站上 20 日线",
      crossed: true,
    });
    expect(readings({ ...point, advancing: 65, declining: 19, above: 34 })).toMatchObject({ crossed: true });
    expect(readings({ ...point, advancing: 40, declining: 15 })).toMatchObject({
      today: "涨跌分化",
      crossed: false,
    });
    expect(readings({ ...point, above: 0, tested: 0 })).toMatchObject({ trend: null, crossed: false });
    expect(proportion(0, 90)).toBe(0);
    expect(proportion(15, 10)).toBeNull();
  });
  it("区分成交份额和可核对的资金净额", () => {
    expect(activityMessage([first, last], byActivity)).toContain("主力净额覆盖不足");
    const complete = activityMessage([{ ...first, flow_pct: -2, flow_count: 6 }, last], byActivity);
    expect(complete).toContain("成交活跃组成交占比上升");
    expect(complete).toContain("成交较少组的主力净额占成交额比例较高");
  });
});
