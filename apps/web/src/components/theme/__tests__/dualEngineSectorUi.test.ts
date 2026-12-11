import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { LeftPaneTab } from "@/types/core";

const WEB_ROOT = resolve(__dirname, "../../..");

const PHASE2_UI_FILES = [
  "components/workstation/LeftMainlineTab.tsx",
  "components/theme/TrendRotationRadarView.tsx",
  "components/screener/SectorDrilldownBar.tsx",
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

  it("wires dual-engine toggle in ThemeRadarWorkstation and resonance sort in EchelonWorkspace", () => {
    const themeSrc = readFileSync(
      resolve(WEB_ROOT, "components/theme/ThemeRadarWorkstation.tsx"),
      "utf-8"
    );
    expect(themeSrc).toContain("趋势轮动·大类主线");
    expect(themeSrc).toContain("短线风口·盘中强弱");
    expect(themeSrc).toContain("TrendRotationRadarView");

    const echelonSrc = readFileSync(
      resolve(WEB_ROOT, "components/echelon/EchelonWorkspace.tsx"),
      "utf-8"
    );
    expect(echelonSrc).toContain("按共振强度");
    expect(echelonSrc).toContain("按成交规模");

    const leftPaneSrc = readFileSync(
      resolve(WEB_ROOT, "components/workstation/LeftWatchlistPane.tsx"),
      "utf-8"
    );
    expect(leftPaneSrc).toContain("LeftMainlineTab");
    expect(leftPaneSrc).toContain('leftTab !== "mainline"');
  });
});
