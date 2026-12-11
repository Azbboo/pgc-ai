import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  emotionBadgeTone,
  getAuctionWeekdayCn,
} from "@/components/screener/AuctionDatePicker";
import {
  filterAndSortSectors,
  resolveSectorStrengthScore,
  sectorGradeMeta,
  sortAuctionCandidates,
  verdictBadge,
} from "@/components/screener/auctionTableHelpers";
import {
  aucStrengthBadgeCls,
  buildAuctionTooltip,
  isCnAuctionWindow,
} from "@/components/workstation/LeftAuctionList";
import type { AuctionCandidateItem, AuctionSectorBoardItem } from "@/types/callAuction";

const WEB_SRC = path.resolve(__dirname, "../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

describe("ADR-006 Phase 2 Call-Auction helpers & pure-Chinese redline", () => {
  it("formats auction strength badges & tooltips without NaN or undefined", () => {
    expect(aucStrengthBadgeCls(85)).toContain("text-up");
    expect(aucStrengthBadgeCls(70)).toContain("text-gold");
    expect(aucStrengthBadgeCls(30)).toContain("text-down");

    const tip = buildAuctionTooltip({
      aucStrength: 82,
      aucSignal: "主线分歧弱转强",
      aucPct: 3.25,
      aucAmtYi: 0.45,
      aucVolRatio: 3.1,
      aucPrevVolPct: 5.4,
    });
    expect(tip).toContain("82");
    expect(tip).toContain("主线分歧弱转强");
    expect(tip).not.toContain("NaN");
    expect(tip).not.toContain("undefined");

    const safeTip = buildAuctionTooltip({ aucStrength: Number.NaN, aucPct: null });
    expect(safeTip).toBe("");
    expect(typeof isCnAuctionWindow()).toBe("boolean");
  });

  it("enforces zero technical/research jargon across new Call-Auction UI components", () => {
    const files = [
      "components/screener/AuctionSectorBoard.tsx",
      "components/screener/AuctionCandidateCards.tsx",
      "components/screener/AuctionDatePicker.tsx",
      "components/screener/CallAuctionWorkspace.tsx",
      "components/screener/AuctionWindVaneStrip.tsx",
      "components/screener/AuctionSectorDiagnosisBar.tsx",
      "components/workstation/LeftAuctionList.tsx",
    ];
    const forbidden = [
      "DuckDB",
      "Redis",
      "WebSocket",
      "MeoZ",
      "VWAP",
      "VBP",
      "SOP",
      "Stage 3",
      "Treemap",
      "LLM",
      "Prompt",
      "Dual Score",
      "O2C",
      "R08",
      "R03",
      "R09",
    ];
    for (const rel of files) {
      const content = readSrc(rel);
      for (const word of forbidden) {
        expect(content).not.toContain(word);
      }
      expect(content.split("\n").length).toBeLessThan(350);
    }

    const extraFiles = [
      "components/screener/AuctionCharts.tsx",
      "components/screener/AuctionStockDetailPanel.tsx",
      "components/screener/auctionTableHelpers.ts",
    ];
    for (const rel of extraFiles) {
      const content = readSrc(rel);
      for (const word of forbidden) {
        expect(content).not.toContain(word);
      }
      expect(content.split("\n").length).toBeLessThan(420);
    }
  });

  it("sorts auction candidates by relative post-auction gain and badges sector supplements", () => {
    const base: AuctionCandidateItem = {
      symbol: "600001.SH",
      code: "600001",
      name: "龙头A",
      strategy_tags: ["r08_weak_to_strong"],
      strategy_labels: ["主线分歧弱转强"],
      hunter_score: 82,
      hunter_grade: "A",
      sector_name: "商业航天",
      sector_score: 18,
      peer_rank: 1,
      seal_state: "none",
      chg_risk_flag: false,
      gate_passed: true,
      veto_reasons: [],
      dual_ai_prob: 78,
      dual_ai_raw: 78,
      pro_score: 80,
      k3_risk: 12,
      dual_veto: false,
      verdict_tier: "CORE_MEAT",
      engine_mode: "量化规则视图",
      m_price: 10.0,
      auc_pct_chg: 3.5,
      auc_amt_yi: 0.6,
      auc_vol_ratio: 2.5,
      auc_to_pre_vol_pct: 5.0,
      auc_net_wan: 1200,
      after_auc_pct: 1.2,
      cur_pct_chg: 4.7,
      brief: {},
    };
    const sup: AuctionCandidateItem = {
      ...base,
      symbol: "600002.SH",
      code: "600002",
      name: "跟风B",
      after_auc_pct: 5.6,
      cur_pct_chg: 9.8,
      is_sector_supplement: true,
      verdict_tier: "WATCH",
    };

    expect(verdictBadge(sup).label).toBe("板块领涨");
    expect(verdictBadge(base).label).toBe("核心抢筹");

    // Default score sort prioritizes strategy candidate over sector supplement
    const byScore = sortAuctionCandidates([sup, base], "score", false);
    expect(byScore[0].symbol).toBe("600001.SH");

    // Relative post-auction gain sort puts +5.6% above +1.2%
    const byAfter = sortAuctionCandidates([base, sup], "after_auc_pct", false);
    expect(byAfter[0].symbol).toBe("600002.SH");
  });

  it("grades 0~100 sector strength safely and filters/sorts sector sidebar items", () => {
    expect(resolveSectorStrengthScore({ strength_score: 88.4, sector_score: 18 })).toBe(88);
    expect(resolveSectorStrengthScore({ sector_score: 18 })).toBe(80);
    expect(resolveSectorStrengthScore({ strength_score: Number.NaN, sector_score: 10 })).toBe(32);

    expect(sectorGradeMeta(85).grade).toBe("S");
    expect(sectorGradeMeta(85).label).toBe("绝对主线");
    expect(sectorGradeMeta(72).grade).toBe("A");
    expect(sectorGradeMeta(56).grade).toBe("B");
    expect(sectorGradeMeta(40).grade).toBe("C");
    expect(sectorGradeMeta(Number.NaN).grade).toBe("C");

    const mk = (overrides: Partial<AuctionSectorBoardItem>): AuctionSectorBoardItem => ({
      theme_code: "T1",
      theme_name: "商业航天",
      stock_count: 20,
      strong_cnt: 6,
      strong_ratio: 0.3,
      auc_net: 1.5e8,
      auc_buy: 2.0e8,
      auc_sell: 5.0e7,
      bs_ratio: 2.5,
      out_ratio: 0.2,
      avg_vr: 3.1,
      avg_chg: 2.8,
      has_net_data: true,
      sector_score: 19,
      strength_score: 89,
      strength_grade: "S",
      is_emerging_small: false,
      is_fake_strong: false,
      after_auc_premium: 1.2,
      ...overrides,
    });

    const list = [
      mk({ theme_code: "T1", theme_name: "商业航天", strength_score: 89, avg_chg: 2.8, auc_net: 1.5e8, after_auc_premium: 1.2 }),
      mk({ theme_code: "T2", theme_name: "AI应用", strength_score: 74, avg_chg: 3.6, auc_net: 2.2e8, after_auc_premium: 2.5 }),
      mk({ theme_code: "T3", theme_name: "机器人", strength_score: 58, avg_chg: 1.1, auc_net: 3.0e7, after_auc_premium: null }),
    ];

    expect(filterAndSortSectors(list, "", "strength").map((x) => x.theme_code)).toEqual(["T1", "T2", "T3"]);
    expect(filterAndSortSectors(list, "", "avg_chg").map((x) => x.theme_code)).toEqual(["T2", "T1", "T3"]);
    expect(filterAndSortSectors(list, "", "auc_net").map((x) => x.theme_code)).toEqual(["T2", "T1", "T3"]);
    expect(filterAndSortSectors(list, "", "after_auc_premium").map((x) => x.theme_code)).toEqual(["T2", "T1", "T3"]);
    expect(filterAndSortSectors(list, "ai", "strength").map((x) => x.theme_code)).toEqual(["T2"]);

    // Verify custom AuctionDatePicker helpers & zero native <select> in CallAuctionWorkspace
    expect(getAuctionWeekdayCn("2026-12-11")).toBe("周五");
    expect(emotionBadgeTone("发酵").cellText).toBe("text-up");
    expect(emotionBadgeTone("退潮").cellText).toBe("text-down");
    expect(readSrc("components/screener/CallAuctionWorkspace.tsx")).not.toContain("<select");
  });
});
