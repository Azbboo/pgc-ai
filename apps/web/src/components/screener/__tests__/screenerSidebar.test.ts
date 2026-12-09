import { describe, expect, it } from "vitest";
import type { StrategyArenaSummaryItem } from "@/types/terminal";
import { buildStrategySidebarModel, suitabilityRank } from "../strategyNavUtils";

const SAMPLE_STRATEGIES: StrategyArenaSummaryItem[] = [
  {
    strategy_id: "first_board_pullback",
    name: "首板后缩量调整",
    short_name: "首板回头",
    tagline: "观察位策略",
    category: "observation",
    category_label: "观察位策略",
    category_order: 5,
    today_hit_count: 4,
    version_id: "first_board_pullback@v1.0",
    version_tag: "v1.0",
    suitability: "慎出手",
    suit_tone: "down",
    win_rate: 44,
    meat_rate: 22,
    avg_close_pct: -0.4,
    big_noodle_rate: 29,
    portfolio_return_pct: -6,
    verified_picks: 18,
    stage_win_rate: 40,
    stage_avg_pct: -0.8,
    is_observation_demoted: true,
  },
  {
    strategy_id: "r08_weak_to_strong",
    name: "主线分歧弱转强",
    short_name: "分歧弱转强",
    tagline: "竞价高开抢筹",
    category: "auction",
    category_label: "早盘竞价",
    category_order: 1,
    today_hit_count: 6,
    version_id: "r08_weak_to_strong@v1.0",
    version_tag: "v1.0",
    suitability: "今日主推",
    suit_tone: "up",
    win_rate: 64,
    meat_rate: 48,
    avg_close_pct: 2.3,
    big_noodle_rate: 11,
    portfolio_return_pct: 24,
    verified_picks: 30,
    stage_win_rate: 68,
    stage_avg_pct: 2.8,
    is_observation_demoted: false,
  },
  {
    strategy_id: "auction_hunter",
    name: "竞价猎手抢筹",
    short_name: "竞价抢筹",
    tagline: "主线温和红开",
    category: "auction",
    category_label: "早盘竞价",
    category_order: 1,
    today_hit_count: 3,
    version_id: "auction_hunter@v1.0",
    version_tag: "v1.0",
    suitability: "适度参与",
    suit_tone: "gold",
    win_rate: 56,
    meat_rate: 39,
    avg_close_pct: 1.4,
    big_noodle_rate: 14,
    portfolio_return_pct: 15,
    verified_picks: 22,
    stage_win_rate: 58,
    stage_avg_pct: 1.5,
    is_observation_demoted: false,
  },
  {
    strategy_id: "first_board",
    name: "今日首板精选",
    short_name: "首板精选",
    tagline: "早盘可买换手首板",
    category: "breakout",
    category_label: "盘中突破打板",
    category_order: 2,
    today_hit_count: 5,
    version_id: "first_board@v1.0",
    version_tag: "v1.0",
    suitability: "今日主推",
    suit_tone: "up",
    win_rate: 60,
    meat_rate: 45,
    avg_close_pct: 1.9,
    big_noodle_rate: 12,
    portfolio_return_pct: 19,
    verified_picks: 25,
    stage_win_rate: 61,
    stage_avg_pct: 2.1,
    is_observation_demoted: false,
  },
];

describe("Screener StrategyNavSidebar model", () => {
  it("groups strategies by scenario, keeps observation collapsed by default, and sorts by suitability", () => {
    const model = buildStrategySidebarModel({
      strategies: SAMPLE_STRATEGIES,
      pinnedIds: ["first_board"],
      query: "",
      onlyRecommended: false,
    });

    expect(model.pinnedItems.map((x) => x.strategy_id)).toEqual(["first_board"]);
    expect(model.groups.map((g) => g.key)).toEqual(["auction", "breakout", "observation"]);

    const auctionGroup = model.groups.find((g) => g.key === "auction")!;
    expect(auctionGroup.defaultCollapsed).toBe(false);
    expect(auctionGroup.items.map((x) => x.strategy_id)).toEqual([
      "r08_weak_to_strong",
      "auction_hunter",
    ]);

    const obsGroup = model.groups.find((g) => g.key === "observation")!;
    expect(obsGroup.defaultCollapsed).toBe(true);
    expect(suitabilityRank("今日主推")).toBeGreaterThan(suitabilityRank("适度参与"));
  });

  it("filters by search query and onlyRecommended toggle cleanly", () => {
    const recOnly = buildStrategySidebarModel({
      strategies: SAMPLE_STRATEGIES,
      pinnedIds: [],
      query: "",
      onlyRecommended: true,
    });
    expect(recOnly.totalMatched).toBe(2);
    expect(recOnly.groups.some((g) => g.key === "observation")).toBe(false);

    const searchRes = buildStrategySidebarModel({
      strategies: SAMPLE_STRATEGIES,
      pinnedIds: [],
      query: "猎手",
      onlyRecommended: false,
    });
    expect(searchRes.totalMatched).toBe(1);
    expect(searchRes.groups[0]?.items[0]?.strategy_id).toBe("auction_hunter");
  });
});
