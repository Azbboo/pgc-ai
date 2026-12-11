import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { StrategyLeaderboardRow, StrategyPerformancePayload, StrategyVersionRecord } from "@/types/terminal";
import {
  computeEvolutionKpis,
  filterAndSortLeaderboard,
  groupVersionsByStrategy,
  selectCleanRaceSeries,
} from "../strategyEvolutionUtils";

const SCREENER_DIR = path.resolve(__dirname, "..");

function makeRow(partial: Partial<StrategyLeaderboardRow> & { version_id: string; strategy_id: StrategyLeaderboardRow["strategy_id"] }): StrategyLeaderboardRow {
  return {
    strategy_name: partial.strategy_id,
    short_name: partial.strategy_id,
    version_tag: "v1.0",
    status: "ACTIVE",
    verified_picks: 20,
    win_rate: 55,
    meat_rate: 60,
    avg_open_pct: 1.0,
    avg_high_pct: 3.5,
    avg_close_pct: 1.4,
    avg_t3_pct: 2.0,
    avg_t5_pct: 2.5,
    profit_loss_ratio: 1.5,
    big_noodle_rate: 12,
    portfolio_return_pct: 10,
    portfolio_final_wan: 110,
    portfolio_max_dd_pct: 5,
    unconstrained_return_pct: 12,
    saved_dd_pct: 2.1,
    ...partial,
  };
}

describe("Strategy Evolution Master-Detail Redesign", () => {
  it("filters auction vs intraday strategies and sorts by return, win_rate, and low_noodle", () => {
    const rows: StrategyLeaderboardRow[] = [
      makeRow({ version_id: "a1", strategy_id: "r08_weak_to_strong", portfolio_return_pct: 24, win_rate: 58, big_noodle_rate: 15 }),
      makeRow({ version_id: "a2", strategy_id: "auction_hunter", portfolio_return_pct: 18, win_rate: 66, big_noodle_rate: 9 }),
      makeRow({ version_id: "i1", strategy_id: "first_board", portfolio_return_pct: 32, win_rate: 52, big_noodle_rate: 22 }),
      makeRow({ version_id: "i2", strategy_id: "first_board_pullback", portfolio_return_pct: 12, win_rate: 61, big_noodle_rate: 6 }),
    ];

    const aucOnly = filterAndSortLeaderboard(rows, { group: "auction", sortBy: "return" });
    expect(aucOnly.map((r) => r.strategy_id)).toEqual(["r08_weak_to_strong", "auction_hunter"]);

    const intraOnly = filterAndSortLeaderboard(rows, { group: "intraday", sortBy: "low_noodle" });
    expect(intraOnly.map((r) => r.strategy_id)).toEqual(["first_board_pullback", "first_board"]);

    const byWin = filterAndSortLeaderboard(rows, { group: "all", sortBy: "win_rate" });
    expect(byWin[0].strategy_id).toBe("auction_hunter");
  });

  it("caps overview race chart to Top 3 ACTIVE leaders plus SHADOW series to avoid spaghetti lines", () => {
    const rows: StrategyLeaderboardRow[] = [
      makeRow({ version_id: "v1", strategy_id: "first_board", portfolio_return_pct: 35 }),
      makeRow({ version_id: "v2", strategy_id: "r08_weak_to_strong", portfolio_return_pct: 28 }),
      makeRow({ version_id: "v3", strategy_id: "auction_hunter", portfolio_return_pct: 22 }),
      makeRow({ version_id: "v4", strategy_id: "first_board_pullback", portfolio_return_pct: 14 }),
      makeRow({ version_id: "v5", strategy_id: "broken_board_rebound", portfolio_return_pct: 8 }),
      makeRow({ version_id: "v6-sh", strategy_id: "first_board", status: "SHADOW", portfolio_return_pct: 40 }),
    ];

    const series: StrategyPerformancePayload["equity_series"] = rows.map((r) => ({
      version_id: r.version_id,
      strategy_id: r.strategy_id,
      label: r.strategy_name,
      status: r.status,
      points: [],
    }));

    const top3 = selectCleanRaceSeries(series, rows, { topN: 3, showAll: false });
    expect(top3.map((s) => s.version_id)).toEqual(["v1", "v2", "v3", "v6-sh"]);

    const all = selectCleanRaceSeries(series, rows, { topN: 3, showAll: true });
    expect(all).toHaveLength(6);
  });

  it("computes finite overview & focused KPIs safely including empty arrays", () => {
    const empty = computeEvolutionKpis([], "ALL");
    expect(Number.isFinite(empty.returnPct)).toBe(true);
    expect(empty.activeCount).toBe(0);

    const rows = [
      makeRow({ version_id: "v1", strategy_id: "first_board", strategy_name: "首板精选", portfolio_return_pct: 30, win_rate: 60 }),
      makeRow({ version_id: "v2", strategy_id: "auction_hunter", strategy_name: "竞价猎手", portfolio_return_pct: 10, win_rate: 50 }),
    ];
    const overview = computeEvolutionKpis(rows, "ALL");
    expect(overview.isOverview).toBe(true);
    expect(overview.returnPct).toBe(30);
    expect(overview.winRate).toBe(55);

    const single = computeEvolutionKpis(rows, "auction_hunter");
    expect(single.isOverview).toBe(false);
    expect(single.scopeTitle).toBe("竞价猎手");
    expect(single.returnPct).toBe(10);
  });

  it("groups and scopes version timeline by focused strategy with ACTIVE before SHADOW before ARCHIVED", () => {
    const versions: StrategyVersionRecord[] = [
      {
        version_id: "fb@1",
        strategy_id: "first_board",
        strategy_name: "首板精选",
        version_tag: "v1.0",
        parent_version_id: "",
        status: "ARCHIVED",
        params: {},
        summary: {},
        change_note: "初始",
        created_at: "2026-11-01",
        promoted_at: "",
      },
      {
        version_id: "fb@2",
        strategy_id: "first_board",
        strategy_name: "首板精选",
        version_tag: "v2.0",
        parent_version_id: "fb@1",
        status: "ACTIVE",
        params: {},
        summary: {},
        change_note: "防炸板",
        created_at: "2026-12-01",
        promoted_at: "2026-12-01",
      },
      {
        version_id: "ah@1",
        strategy_id: "auction_hunter",
        strategy_name: "竞价猎手",
        version_tag: "v1.0",
        parent_version_id: "",
        status: "ACTIVE",
        params: {},
        summary: {},
        change_note: "默认",
        created_at: "2026-11-01",
        promoted_at: "2026-11-01",
      },
    ];

    const allGroups = groupVersionsByStrategy(versions, "ALL");
    expect(allGroups).toHaveLength(2);

    const fbOnly = groupVersionsByStrategy(versions, "first_board");
    expect(fbOnly).toHaveLength(1);
    expect(fbOnly[0].versions.map((v) => v.status)).toEqual(["ACTIVE", "ARCHIVED"]);
  });

  it("keeps all redesigned evolution files under 500 lines, pure Chinese, and free of stale 6大策略/7策略 labels", () => {
    const files = [
      "strategyEvolutionUtils.ts",
      "StrategyEvolutionSidebar.tsx",
      "StrategyEvolutionOverviewCards.tsx",
      "EvolutionProposalCard.tsx",
      "StrategyEvolutionPanel.tsx",
      "StrategyEvolutionLabSection.tsx",
      "StrategyEquityChart.tsx",
      "EmotionStrategyMatrix.tsx",
      "StrategyHistoryTable.tsx",
    ];
    for (const f of files) {
      const content = fs.readFileSync(path.join(SCREENER_DIR, f), "utf-8");
      const lines = content.split("\n").length;
      expect(lines, `${f} must stay under 500 lines`).toBeLessThan(500);
      expect(content, `${f} must not contain stale 6大策略 copy`).not.toContain("6大策略");
      expect(content, `${f} must not contain stale 7策略赛马 copy`).not.toContain("7策略赛马");
      expect(content, `${f} must not leak dev jargon`).not.toMatch(/\b(DuckDB|Redis|JWT|WebSocket|Polygon|Massive|OPRA|MeoZ)\b/i);
    }
  });
});
