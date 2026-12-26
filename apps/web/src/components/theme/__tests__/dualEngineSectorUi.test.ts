import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { DEFAULT_STRATEGY_CATEGORIES } from "@/components/screener/strategyNavUtils";
import { readScreen } from "../discoveryRoute";
import { filterAndSortLeaderboard, isTrendStrategy } from "@/components/screener/strategyEvolutionUtils";
import type { LeftPaneTab } from "@/types/core";
import type { StrategyId, StrategyLeaderboardRow } from "@/types/screener";

const WEB_ROOT = resolve(__dirname, "../../..");

const PHASE2_UI_FILES = [
  "components/workstation/LeftMainlineTab.tsx",
  "components/theme/ThemeRadarWorkstation.tsx",
  "components/theme/ThemeSectorSidebar.tsx",
  "components/theme/ThemeTrendCapitalCharts.tsx",
  "components/theme/ThemeMainlineCompareChart.tsx",
  "components/theme/ThemeConstituentsPanel.tsx",
];

// Technical / supplier jargon strictly forbidden in A-share user-facing copy (AGENTS.md Rule 2)
const FORBIDDEN_VISIBLE_TERMS = [
  "DuckDB",
  "Redis",
  "MeoZ",
  "Polygon",
  "Massive",
  "OPRA",
  "VWAP",
  "Treemap",
  "WebSocket",
  "IGNITE",
  "BLEED",
  "LAGGARD",
  "Rolling 20D",
];

describe("ADR-007 Phase 2 Dual-Engine Sector UI Guardrails", () => {
  it("supports mainline tab in LeftPaneTab union", () => {
    const tab: LeftPaneTab = "mainline";
    expect(tab).toBe("mainline");
  });

  it("keeps all newly added Phase 2 UI components modular (< 500 lines) and free of dev jargon", () => {
    for (const rel of PHASE2_UI_FILES) {
      const fullPath = resolve(WEB_ROOT, rel);
      const src = readFileSync(fullPath, "utf-8");
      const lines = src.split("\n");
      expect(lines.length, `${rel} exceeded 500 lines`).toBeLessThan(500);

      for (const term of FORBIDDEN_VISIBLE_TERMS) {
        expect(src, `${rel} leaked forbidden term: ${term}`).not.toContain(term);
      }

      // Ensure tabular financial numerals are applied
      expect(src, `${rel} must use font-mono-num for numeric alignment`).toContain("font-mono-num");
    }
  });

  it("unifies theme radar without hardcoded 12 mainlines or split short-term wind mode", () => {
    const themeSrc = readFileSync(
      resolve(WEB_ROOT, "components/theme/ThemeRadarWorkstation.tsx"),
      "utf-8"
    );
    expect(themeSrc).toContain("实战题材");
    expect(themeSrc).toContain("标准行业");
    expect(themeSrc).toContain("多主线轮动对比");
    expect(themeSrc).toContain("ThemeTrendCapitalCharts");
    expect(themeSrc).toContain("ThemeConstituentsPanel");
    expect(themeSrc).not.toContain("12大主线");
    expect(themeSrc).not.toContain("短线风口·盘中强弱");

    const leftMainlineSrc = readFileSync(
      resolve(WEB_ROOT, "components/workstation/LeftMainlineTab.tsx"),
      "utf-8"
    );
    expect(leftMainlineSrc).toContain("实战题材");
    expect(leftMainlineSrc).toContain("标准行业");
    expect(leftMainlineSrc).not.toContain("超级主线");

    const screenerSrc = readFileSync(
      resolve(WEB_ROOT, "components/screener/StockScreenerWorkspace.tsx"),
      "utf-8"
    );
    expect(screenerSrc).toContain("ScreenerSectorBar");

    const echelonSrc = readFileSync(
      resolve(WEB_ROOT, "components/echelon/EchelonWorkspace.tsx"),
      "utf-8"
    );
    expect(echelonSrc).toContain("晋级漏斗");
    expect(echelonSrc).not.toContain("SectorTreemapChart");

    const leftPaneSrc = readFileSync(
      resolve(WEB_ROOT, "components/workstation/LeftWatchlistPane.tsx"),
      "utf-8"
    );
    expect(leftPaneSrc).toContain("LeftMainlineTab");
    expect(leftPaneSrc).toContain('leftTab !== "mainline"');
  });

  it("supports ADR-007 Phase 3 trend_rotation strategies, evolution trend filter & pure Chinese badges", () => {
    const trendIds: StrategyId[] = [
      "sector_resonance_trend",
      "inst_vcp_breakout",
      "trend_core_dip_v2",
      "consumer_dividend_rotation",
      "chan_structure_buy", "breakout_pullback_vcp",
    ];
    expect(trendIds).toHaveLength(6);
    for (const id of trendIds) {
      const query = new URLSearchParams({ scene: id, day: "2026-12-21", display: "timeline" });
      expect(readScreen(query, false)).toMatchObject({ selectionId: id, displayMode: "timeline" });
      expect(isTrendStrategy(id)).toBe(true);
    }
    expect(DEFAULT_STRATEGY_CATEGORIES.some((c) => c.key === "trend_rotation")).toBe(true);

    const mockRows: StrategyLeaderboardRow[] = [
      {
        version_id: "r08@v1",
        strategy_id: "r08_weak_to_strong",
        strategy_name: "分歧弱转强",
        short_name: "分歧弱转强",
        version_tag: "v1.0",
        status: "ACTIVE",
        verified_picks: 20,
        win_rate: 60,
        meat_rate: 50,
        avg_open_pct: 1.0,
        avg_high_pct: 3.0,
        avg_close_pct: 1.5,
        avg_t3_pct: 2.0,
        avg_t5_pct: 2.5,
        profit_loss_ratio: 1.5,
        big_noodle_rate: 10,
        portfolio_return_pct: 18,
        portfolio_final_wan: 118,
        portfolio_max_dd_pct: 5,
        unconstrained_return_pct: 20,
        saved_dd_pct: 2,
      },
      {
        version_id: "srt@v1",
        strategy_id: "sector_resonance_trend",
        strategy_track: "TREND_ROTATION",
        eval_horizon: "T10_T20",
        strategy_name: "板块共振·趋势启动",
        short_name: "板块趋势",
        version_tag: "v1.0",
        status: "ACTIVE",
        verified_picks: 18,
        win_rate: 62,
        meat_rate: 55,
        avg_open_pct: 0.6,
        avg_high_pct: 2.8,
        avg_close_pct: 4.5,
        avg_t3_pct: 3.1,
        avg_t5_pct: 4.2,
        avg_t10_pct: 6.8,
        avg_t20_pct: 11.4,
        profit_loss_ratio: 2.1,
        big_noodle_rate: 6,
        portfolio_return_pct: 22,
        portfolio_final_wan: 122,
        portfolio_max_dd_pct: 4.5,
        unconstrained_return_pct: 25,
        saved_dd_pct: 1.5,
      },
    ];
    const trendOnly = filterAndSortLeaderboard(mockRows, { group: "trend", sortBy: "return" });
    expect(trendOnly.map((r) => r.strategy_id)).toEqual(["sector_resonance_trend"]);

    const tableSrc = readFileSync(
      resolve(WEB_ROOT, "components/screener/ScreenerResultsTable.tsx"),
      "utf-8"
    );
    expect(tableSrc).toContain("逆势豁免");
    expect(tableSrc).toContain("基本面提示");
  });
});
