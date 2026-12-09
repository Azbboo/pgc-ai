import { describe, expect, it } from "vitest";
import type { KolReviewItem } from "@/types/intel";
import {
  filterAndSortStockGroups,
  groupReviewsByStock,
  isSystemHotReview,
} from "../kolFeedHelpers";

function makeReview(overrides: Partial<KolReviewItem>): KolReviewItem {
  return {
    review_id: "r1",
    trade_date: "2026-12-09",
    symbol: "002268.SZ",
    stock_name: "电科网安",
    author_id: "kol-live-1",
    author_name: "实盘博主A",
    author_tier: "A",
    school_tag: "淘股吧实战博主",
    source_platform: "淘股吧",
    source_url: "https://www.tgb.cn/a/1",
    published_at: "2026-12-09 14:20:00",
    stance: "BULL",
    summary_text: "放量反包涨停",
    key_levels_text: "5日线",
    is_ai_simulated: false,
    crosscheck_grade: "共振关注",
    crosscheck_note: "盘面承接良好",
    entry_close: 22.5,
    t1_close_pct: 3.5,
    t3_close_pct: null,
    outcome_status: "PARTIAL",
    scorecard: null,
    ...overrides,
  };
}

describe("kolFeedHelpers stock-centric grouping & system-hot separation", () => {
  it("groups multiple human reviews under one stock and turns system hot rank into a badge", () => {
    const reviews: KolReviewItem[] = [
      makeReview({
        review_id: "r1",
        symbol: "002268.SZ",
        stock_name: "电科网安",
        author_name: "天海龙",
        published_at: "2026-12-09 14:00:00",
        stance: "BULL",
      }),
      makeReview({
        review_id: "r2",
        symbol: "002268.SZ",
        stock_name: "电科网安",
        author_name: "张北论道",
        published_at: "2026-12-09 14:30:00",
        stance: "PULLBACK",
      }),
      makeReview({
        review_id: "sys1",
        symbol: "002268.SZ",
        stock_name: "电科网安",
        author_id: null,
        author_name: "淘股吧人气热榜",
        published_at: "2026-12-09 14:40:00",
        stance: "DIVERGE",
        is_system_hot: true,
        summary_text: "位列淘股吧实时人气第2名",
      }),
      makeReview({
        review_id: "sys-only",
        symbol: "600000.SH",
        stock_name: "浦发银行",
        author_id: null,
        author_name: "淘股吧人气热榜",
        is_system_hot: true,
      }),
    ];

    expect(isSystemHotReview(reviews[2])).toBe(true);
    expect(isSystemHotReview(reviews[0])).toBe(false);

    const groups = groupReviewsByStock(reviews);
    expect(groups).toHaveLength(1);
    expect(groups[0].symbol).toBe("002268.SZ");
    expect(groups[0].reviews).toHaveLength(2);
    expect(groups[0].uniqueAuthors).toEqual(["张北论道", "天海龙"]);
    expect(groups[0].hasHotRankBadge).toBe(true);
    expect(groups[0].stanceCounts).toEqual({ BULL: 1, PULLBACK: 1, DIVERGE: 0, BEAR: 0 });
  });

  it("supports sorting by latest, most_discussed, bull_consensus and stance filtering", () => {
    const groups = groupReviewsByStock([
      makeReview({
        review_id: "a1",
        symbol: "000158.SZ",
        stock_name: "常山北明",
        author_name: "作者1",
        published_at: "2026-12-09 15:00:00",
        stance: "BEAR",
      }),
      makeReview({
        review_id: "b1",
        symbol: "600410.SH",
        stock_name: "华胜天成",
        author_name: "作者2",
        published_at: "2026-12-09 13:00:00",
        stance: "BULL",
      }),
      makeReview({
        review_id: "b2",
        symbol: "600410.SH",
        stock_name: "华胜天成",
        author_name: "作者3",
        published_at: "2026-12-09 13:10:00",
        stance: "BULL",
      }),
    ]);

    const byLatest = filterAndSortStockGroups(groups, {
      stance: "ALL",
      sortBy: "latest",
      search: "",
    });
    expect(byLatest.map((g) => g.symbol)).toEqual(["000158.SZ", "600410.SH"]);

    const byMost = filterAndSortStockGroups(groups, {
      stance: "ALL",
      sortBy: "most_discussed",
      search: "",
    });
    expect(byMost.map((g) => g.symbol)).toEqual(["600410.SH", "000158.SZ"]);

    const bullOnly = filterAndSortStockGroups(groups, {
      stance: "BULL",
      sortBy: "bull_consensus",
      search: "",
    });
    expect(bullOnly.map((g) => g.symbol)).toEqual(["600410.SH"]);
  });
});
