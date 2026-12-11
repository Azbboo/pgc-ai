import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  sortAuctionCandidates,
  verdictBadge,
} from "@/components/screener/auctionTableHelpers";
import {
  aucStrengthBadgeCls,
  buildAuctionTooltip,
  isCnAuctionWindow,
} from "@/components/workstation/LeftAuctionList";
import type { AuctionCandidateItem } from "@/types/callAuction";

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
      "components/screener/CallAuctionWorkspace.tsx",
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
});
