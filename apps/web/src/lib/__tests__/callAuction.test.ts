import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  aucStrengthBadgeCls,
  buildAuctionTooltip,
  isCnAuctionWindow,
} from "@/components/workstation/LeftAuctionList";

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
  });
});
