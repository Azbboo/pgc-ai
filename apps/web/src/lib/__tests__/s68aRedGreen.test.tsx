import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const WEB_ROOT = resolve(process.cwd());
const SRC_ROOT = resolve(WEB_ROOT, "src");

function readSrc(rel: string): string {
  return readFileSync(resolve(SRC_ROOT, rel), "utf8");
}

describe("PGC-S68A red-to-green baseline business invariants", () => {
  it("M1: root layout mounts MotionRootProvider and preserves exact CSS cascade order", () => {
    const layout = readSrc("app/layout.tsx");
    expect(layout).toContain("MotionRootProvider");
    const tokensIdx = layout.indexOf("./tokens.css");
    const globalsIdx = layout.indexOf("./globals.css");
    const overlaysIdx = layout.indexOf("./motionOverlays.css");
    const workspaceIdx = layout.indexOf("./workspace.css");
    const skinsIdx = layout.indexOf("./skins.css");
    expect(tokensIdx).toBeGreaterThan(-1);
    expect(globalsIdx).toBeGreaterThan(tokensIdx);
    expect(overlaysIdx).toBeGreaterThan(globalsIdx);
    expect(workspaceIdx).toBeGreaterThan(overlaysIdx);
    expect(skinsIdx).toBeGreaterThan(workspaceIdx);
  });

  it("M1: all 3 motion.* consumers migrate cleanly to m.* with zero ignoreStrict", () => {
    for (const rel of [
      "components/about/AboutMotionPrimitives.tsx",
      "components/atlas/AtlasStudio25DStage.tsx",
      "components/atlas/AtlasGeoMapCanvas.tsx",
    ]) {
      const src = readSrc(rel);
      expect(src, `${rel} must not render <motion.*>`).not.toMatch(/<motion\.[a-zA-Z]+/);
      expect(src, `${rel} must not bypass strict mode`).not.toContain("ignoreStrict");
      expect(src, `${rel} must use m.*`).toMatch(/<m\.[a-zA-Z]+/);
    }
    expect(readSrc("components/about/AboutLandingPage.tsx")).toContain('<MotionConfig reducedMotion="user">');
    expect(readSrc("components/auth/AuthHeroShowcase.tsx")).toContain('<MotionConfig reducedMotion="user">');
  });

  it("M1 (R0-04): shared rails keep unconditional wrapper identity without remounting interactive containers", () => {
    for (const rel of [
      "components/shared/UnderlineTabs.tsx",
      "components/layout/FlightDeckBar.tsx",
      "components/workstation/CopilotTabsBar.tsx",
      "components/trade/TradeNavigation.tsx",
    ]) {
      expect(existsSync(resolve(SRC_ROOT, rel)), `${rel} must exist`).toBe(true);
      const src = readSrc(rel);
      expect(src, `${rel} uses StableLayoutGroup`).toContain("<StableLayoutGroup");
      expect(src, `${rel} must not conditionally swap LayoutGroup wrapper`).not.toMatch(
        /railActive\s*\?\s*<LayoutGroup/
      );
    }
  });

  it("M2: @number-flow/react is exact-pinned and mounted strictly at the 4 approved business sites", () => {
    const pkg = JSON.parse(readFileSync(resolve(WEB_ROOT, "package.json"), "utf8")) as {
      dependencies?: Record<string, string>;
    };
    const version = pkg.dependencies?.["@number-flow/react"] ?? "";
    expect(version).toMatch(/^\d+\.\d+\.\d+$/);

    const quoteHeader = readSrc("components/workstation/StockQuoteHeader.tsx");
    expect(quoteHeader).toContain("<PrecisionNumber");
    expect(quoteHeader).toContain("contextKey={quoteContextKey}");
    expect(quoteHeader).not.toMatch(/<strong[^>]*key=\{flash/);

    expect(readSrc("components/workstation/TodayPanel.tsx")).toContain("<PrecisionNumber");
    expect(readSrc("components/trade/JournalGlance.tsx")).toContain("<PrecisionNumber");
    expect(readSrc("components/about/AboutMotionPrimitives.tsx")).toContain("<PrecisionNumber");
  });

  it("M3 (R0-01/R0-02): overlays enforce closed pointer-events !important, inert dialogs, and valid FillsDialog binding", () => {
    expect(existsSync(resolve(SRC_ROOT, "app/motionOverlays.css")), "app/motionOverlays.css must exist").toBe(true);
    const css = readSrc("app/motionOverlays.css");
    expect(css).toContain("pointer-events: none !important;");
    expect(css).toContain('html[data-theme-switching="true"]');

    const controlled = readSrc("components/shared/ControlledDialog.tsx");
    expect(controlled).toContain("inert={inert ?? (!isOpen || undefined)}");
    expect(controlled).toContain("onKeyDownCapture");

    const atlasModal = readSrc("components/atlas/AtlasTrackFactoryModal.tsx");
    expect(atlasModal).toContain("if (!open || !draft) return;");
    expect(atlasModal).toContain("if (!open || !accessToken || !editingTrack?.track_key) return;");

    const sectorDossier = readSrc("components/theme/SectorDossier.tsx");
    expect(sectorDossier).toContain("inert={!open || undefined}");
    expect(sectorDossier).toContain("onKeyDownCapture");

    const strategyReport = readSrc("components/screener/StrategyReport.tsx");
    expect(strategyReport).toContain("inert={!open || undefined}");
    expect(strategyReport).toContain("onKeyDownCapture");

    const calibrate = readSrc("components/onboarding/WorkbenchCalibrateModal.tsx");
    expect(calibrate).toContain('open ? "z-[95]" : "z-[92]"');
    expect(calibrate).toContain("inert={!open || undefined}");

    const tradingLayer = readSrc("components/workstation/TradingLayer.tsx");
    expect(tradingLayer).toContain("validDays.has(activeDay)");
    expect(tradingLayer).toContain("pendingLocate");
    const fillsDialog = readSrc("components/workstation/FillsDialog.tsx");
    expect(fillsDialog).toContain("first?.seq != null");
  });

  it("M4 (R0-06/R0-07): flagship skins avoid text-backdrop flash darkening and flat skins carry zero rail pill shadow", () => {
    const globalsCss = readSrc("app/globals.css");
    expect(globalsCss).toMatch(/@keyframes tick-flash-up\s*\{[^}]*background-color:\s*transparent/);
    expect(globalsCss).toMatch(/@keyframes tick-flash-down\s*\{[^}]*background-color:\s*transparent/);

    const tradeNav = readSrc("components/trade/TradeNavigation.tsx");
    expect(tradeNav).not.toContain("shadow-sm");

    const skinsCss = readSrc("app/skins.css");
    expect(skinsCss).toContain('[data-motion-rail] :is(button, a) > span[aria-hidden="true"]');
  });

  it("M5/M6 (R0-03/R0-05): agent dismiss uses same-round controller and RevealBlock cancels WAAPI handle on pause/focus", () => {
    const workspace = readSrc("components/agent/AgentWarRoomWorkspace.tsx");
    expect(workspace).toContain("refreshEpoch");
    const overview = readSrc("components/agent/WarRoomOverviewTab.tsx");
    expect(overview).toContain("useDismissCollapse");

    const aboutMotion = readSrc("components/about/AboutMotionPrimitives.tsx");
    expect(aboutMotion).toContain("activeAnimRef");
    expect(aboutMotion).toContain("settleActiveAnim");
  });
});
