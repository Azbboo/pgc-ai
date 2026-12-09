import fs from "node:fs";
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
    expect(rightPane).toContain("量化规则视图");
    expect(rightPane).toContain("大模型双视角");
    expect(rightPane).toContain("AbortController");
    expect(rightPane).not.toContain("多流派会诊");

    const chatPane = readSrc("components/agent/WarRoomChatPane.tsx");
    expect(chatPane).toContain("双视角研判");
    expect(chatPane).toContain("立场判定");
    expect(chatPane).toContain("触发价位");
    expect(chatPane).toContain("失效证伪");
    expect(chatPane).toContain("反方风险");
    expect(chatPane).toContain("量化规则视图");

    const conclusionPane = readSrc("components/agent/WarRoomConclusionPane.tsx");
    expect(conclusionPane).toContain("量化规则视图");
    expect(conclusionPane).not.toContain("加AI精选自选");
  });
});
