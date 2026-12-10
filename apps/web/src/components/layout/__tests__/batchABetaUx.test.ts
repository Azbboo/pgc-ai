import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

function lineCount(relPath: string): number {
  return readSrc(relPath).split("\n").length;
}

describe("Batch A public beta UX, state sync, and semantic color invariants", () => {
  it("decouples UI status colors from market red-up/green-up overrides", () => {
    const tokens = readSrc("app/tokens.css");
    expect(tokens).toContain("--status-danger-rgb:");
    expect(tokens).toContain("--status-success-rgb:");
    const greenUpBlock = tokens.slice(tokens.indexOf('[data-color-scheme="green-up"]'), tokens.indexOf("Market Emotion"));
    expect(greenUpBlock).not.toContain("--status-danger-rgb");
    expect(greenUpBlock).not.toContain("--status-success-rgb");
  });

  it("removes hardcoded demo sopPicks, pins synced prices, and resets full user state on logout", () => {
    const initial = useTerminalStore.getState();
    expect(initial.sopPicks).toEqual([]);

    initial.syncPriceRulerToSandbox("300502.SZ", { trig: 100.5, stop: 94.2, target: 118.0 });
    const afterSync = useTerminalStore.getState();
    expect(afterSync.customPricesPinned).toBe(true);
    expect(afterSync.customPricesSymbol).toBe("300502.SZ");
    expect(afterSync.customTrigPrice).toBe(100.5);

    afterSync.setWatchlist(["全部", "主线"], [
      {
        symbol: "600410.SH",
        code: "600410",
        name: "测试标的",
        industry: "算力",
        group_name: "主线",
        price: 12.3,
        chg: 2.1,
        boards: 1,
        volMult: 1.5,
      },
    ]);
    afterSync.setSopFields({ sopPicks: ["600410.SH"] });
    afterSync.resetUserPortfolio();
    const afterReset = useTerminalStore.getState();
    expect(afterReset.watchlistItems).toEqual([]);
    expect(afterReset.sopPicks).toEqual([]);
    expect(afterReset.customPricesPinned).toBe(false);
  });

  it("mounts guest gate, unified notification drawer, onboarding, and 401-only logout in shell", () => {
    const shell = readSrc("components/layout/TerminalShell.tsx");
    expect(shell).toContain("GuestLoginGateModal");
    expect(shell).toContain("UnifiedNotificationDrawer");
    expect(shell).toContain("BetaOnboardingBanner");
    expect(shell).toContain("err.status === 401");

    const topBar = readSrc("components/layout/TopWorkstationBar.tsx");
    expect(topBar).toContain("openNotificationDrawer");
    expect(topBar).toContain("回溯");

    const usBench = readSrc("components/us/UsOptionsWorkbench.tsx");
    expect(usBench).toContain("toggleLeftPane");
    expect(usBench).toContain("toggleRightPane");

    const commands = readSrc("components/modals/commandPaletteCommands.ts");
    expect(commands).toContain('id: "go-agent"');
    expect(commands).toContain('id: "go-atlas"');
    expect(commands).toContain('id: "switch-us"');
  });

  it("keeps all new Batch A files < 500 lines and free of prohibited jargon or native dialogs", () => {
    const newFiles = [
      "components/modals/GuestLoginGateModal.tsx",
      "components/layout/UnifiedNotificationDrawer.tsx",
      "components/layout/BetaOnboardingBanner.tsx",
      "lib/sopSync.ts",
    ];
    const forbidden = [
      /\bDuckDB\b/i,
      /\bRedis\b/i,
      /\bJWT\b/i,
      /\bAPI\b/i,
      /\bJSON\b/i,
      /\bWebSocket\b/i,
      /\bPolygon\b/i,
      /\bMassive\b/i,
      /\bOPRA\b/i,
      /工程/,
      /\bMeoZ\b/i,
    ];
    for (const rel of newFiles) {
      expect(lineCount(rel), `${rel} should stay < 500 lines`).toBeLessThan(500);
      const raw = readSrc(rel);
      const withoutImports = raw
        .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?$/gm, "")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "");
      const jsxText = Array.from(withoutImports.matchAll(/>([^<>{}\n]+)</g)).map((m) => m[1]);
      const literals = Array.from(
        withoutImports.matchAll(/["'`]([^"'`\n]*(?:[\u4e00-\u9fff]| )[^"'`\n]*)["'`]/g)
      ).map((m) => m[1]);
      const userText = [...jsxText, ...literals].join("\n");
      for (const re of forbidden) {
        expect(re.test(userText), `${rel} matched forbidden term ${re}`).toBe(false);
      }
      expect(/\b(?:window\.)?(?:alert|confirm|prompt)\s*\(/.test(withoutImports)).toBe(false);
    }
  });
});
