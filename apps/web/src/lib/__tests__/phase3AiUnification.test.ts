import fs from "node:fs";
import { canReference, copilotSourceLabel } from "../researchSource";
import path from "node:path";
import { describe, expect, it } from "vitest";

const WEB_SRC = path.resolve(__dirname, "../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

describe("ADR-006 Phase 3 AI unification & honest quant labels", () => {
  it("strips fake-AI badges from deterministic research pool & screener views", () => {
    const detFiles = [
      "components/screener/StockScreenerWorkspace.tsx",
      "components/screener/ResearchPoolSidebar.tsx",
      "components/screener/ScreenerQuadrantChart.tsx",
      "components/screener/StrategyEvolutionPanel.tsx",
      "components/screener/StrategyEvolutionLabSection.tsx",
      "components/shared/StockContextMenu.tsx",
      "components/workstation/CenterChartTerminal.tsx",
      "components/modals/StockQuickViewModal.tsx",
      "components/echelon/EchelonWorkspace.tsx",
      "components/theme/ThemeRadarWorkstation.tsx",
      "components/modals/ShortcutsHelpModal.tsx",
      "components/modals/commandPaletteCommands.ts",
      "components/auth/AuthHeroShowcase.tsx",
      "components/agent/WarRoomDrawerModal.tsx",
    ];
    for (const rel of detFiles) {
      const src = readSrc(rel);
      expect(src).not.toContain("AI 评级");
      expect(src).not.toContain("AI 分级");
      expect(src).not.toContain("AI待审");
    }
  });

  it("renders explicit honest engine labels and 4-element verdict card in copilot & war room", () => {
    const rightPane = readSrc("components/workstation/RightCopilotPane.tsx");
    expect(rightPane).toContain("copilotSourceLabel");
    expect(copilotSourceLabel("量化规则视图")).toBe("规则核验");
    expect(copilotSourceLabel("零大模型确定性结算")).toBe("规则核验");
    expect(copilotSourceLabel("大模型")).toBe("大模型研判");
    expect(copilotSourceLabel("大模型双视角")).toBe("大模型双视角");
    expect(copilotSourceLabel()).toBe("来源待核对");
    expect(canReference({ engineMode: "大模型交易参谋" })).toBe(true);
    for (const turn of [
      {},
      { engineMode: "连接中断提示" },
      { engineMode: "大模型", stopped: true },
      { engineMode: "大模型", isStreaming: true },
      { engineMode: "量化规则视图", interrupted: true },
    ]) {
      expect(canReference(turn)).toBe(false);
    }
    expect(rightPane).toContain("AbortController");
    expect(rightPane).not.toContain("多流派会诊");

    const chatPane = readSrc("components/agent/WarRoomChatPane.tsx");
    expect(readSrc("components/advisor/AdvisorControlStrip.tsx")).toContain("深度多空会诊");
    expect(copilotSourceLabel("服务降级")).toBe("服务降级");
    expect(canReference({ engineMode: "服务降级" })).toBe(false);
    const debate = readSrc("components/advisor/AdvisorDebateCards.tsx");
    for (const target of [chatPane, readSrc("components/workstation/CopilotReply.tsx")]) {
      expect(target).toContain("AdvisorDebateCards");
      expect(target).toContain("AdvisorDegradedBanner");
    }
    expect(debate).toContain("立场判定");
    expect(debate).toContain("触发价位");
    expect(debate).toContain("失效证伪");
    expect(debate).toContain("反方风险");
    expect(chatPane).toContain("量化规则视图");

    const conclusionPane = readSrc("components/agent/WarRoomConclusionPane.tsx");
    expect(conclusionPane).toContain("量化规则视图");
    expect(conclusionPane).not.toContain("加AI精选自选");
  });
});
