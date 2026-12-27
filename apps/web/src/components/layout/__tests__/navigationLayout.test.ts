import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { CN_ACT_DESTINATIONS, CN_FLIGHT_ACTS } from "../flightDeckModel";

const memoryStorage = new Map<string, string>();
if (typeof globalThis.localStorage === "undefined") {
  Object.defineProperty(globalThis, "localStorage", {
    value: {
      getItem: (k: string) => memoryStorage.get(k) ?? null,
      setItem: (k: string, v: string) => {
        memoryStorage.set(k, v);
      },
      removeItem: (k: string) => {
        memoryStorage.delete(k);
      },
      clear: () => {
        memoryStorage.clear();
      },
    },
    configurable: true,
  });
}

import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

describe("FlightDeckBar, UnderlineTabs & slim TopWorkstationBar", () => {
  beforeEach(() => {
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.getState().clearAuth();
  });

  it("defines 4 unique CN_FLIGHT_ACTS and exposes all 6 core A-share workbenches across deck and mobile nav", () => {
    expect(CN_FLIGHT_ACTS.map((item) => item.id)).toEqual([
      "auction",
      "watch",
      "research",
      "review",
    ]);

    const ids = new Set(CN_FLIGHT_ACTS.map((x) => x.id));
    const keys = new Set(CN_FLIGHT_ACTS.map((x) => x.keyHint));
    expect(ids.size).toBe(CN_FLIGHT_ACTS.length);
    expect(keys.size).toBe(CN_FLIGHT_ACTS.length);

    const mobileRail = readSrc("components/layout/PrimaryNavRail.tsx");
    const mobileBar = readSrc("components/layout/MobileNavBar.tsx");
    const actHrefs = Object.values(CN_ACT_DESTINATIONS).flatMap((list) => list.map(([, , href]) => href));
    const reachableText = [
      ...CN_FLIGHT_ACTS.map((x) => x.href),
      ...actHrefs,
      mobileRail,
      mobileBar,
    ].join("\n");
    for (const path of [
      "/", "/theme", "/theme?panel=echelon", "/theme?panel=atlas", "/screener",
      "/agent", "/review", "/trade", "/trade?tab=plan", "/account",
    ]) {
      expect(reachableText, `${path} must stay reachable`).toContain(path);
    }
    for (const retired of ['"/plan"', '"/echelon"', '"/atlas"', '"/intel"', '"/research"', '"/replay"']) {
      expect(reachableText, `${retired} must not appear in primary navigation`).not.toContain(retired);
    }
  });

  it("单一时间轨共享唯一的工作标签容器，且彻底移除经典侧栏与 navMode 分支", () => {
    const shell = readSrc("components/layout/TerminalShell.tsx");
    expect(shell.match(/<WorkspaceTabs>/g)).toHaveLength(1);
    expect(shell).toMatch(/<WorkspaceTabs>[\s\S]*<FlightDeckBar[\s\S]*<\/WorkspaceTabs>/);
    expect(shell).not.toMatch(/ClassicWorkbar|ClassicNavRail|<PrimaryNavRail|data-nav-mode|navMode/);
    expect(shell).toContain("<QuickFillDrawer");
    expect(readSrc("components/layout/WorkspaceTabs.tsx")).toContain("items.length > 1");
    expect(readSrc("components/layout/PrimaryNavRail.tsx")).toContain('href: "/theme?panel=echelon"');
    expect(readSrc("components/layout/PrimaryNavRail.tsx").split("\n").length).toBeLessThan(260);
    expect(readSrc("app/workspace.css")).not.toMatch(/主视图导航栏|pgc-classic-rail|pgc-tab-tools|data-nav-mode/);
    expect(readSrc("components/layout/FlightDeckBar.tsx")).toContain("useQuoteClock()");
    expect(readSrc("hooks/useQuoteClock.ts")).toContain("window.clearTimeout(timer)");
    expect(readSrc("components/layout/TopWorkstationBar.tsx")).toContain("快捷键指南 (?)");
    expect(readSrc("components/modals/ShortcutsHelpModal.tsx")).not.toContain("左侧主导航栏");
  });

  it("游客只收到登录提示，隐私遮挡或切到美股时不允许打开速记", () => {
    const store = useTerminalStore.getState();
    store.setQuickFillOpen(true);
    expect(useTerminalStore.getState().quickFillOpen).toBe(false);
    expect(useTerminalStore.getState().guestAuthGate?.reason).toContain("记录实盘或模拟成交");
    store.closeGuestAuthGate();
    useAuthStore.getState().setAuth({ user_id: "1", role: "member", username: "test", display_name: "甲" }, "test");
    for (const field of ["hideSymbols", "hideResearch", "privacyMode"]) {
      useTerminalStore.setState({ [field]: true });
      store.setQuickFillOpen(true);
      expect(useTerminalStore.getState().quickFillOpen).toBe(false);
      useTerminalStore.setState({ [field]: false });
    }
    store.setMarketMode("US");
    store.setQuickFillOpen(true);
    expect(useTerminalStore.getState().quickFillOpen).toBe(false);
    store.setMarketMode("CN_A");
    store.setQuickFillOpen(true);
    expect(useTerminalStore.getState().quickFillOpen).toBe(true);
    useAuthStore.getState().clearAuth();
    expect(useTerminalStore.getState().quickFillOpen).toBe(false);
  });

  it("removes top-bar view-switcher buttons and keeps new navigation components under 500 lines & jargon-free", () => {
    const topbar = readSrc("components/layout/TopWorkstationBar.tsx");
    expect(topbar).not.toContain('aria-label="主视图切换"');

    const newFiles = [
      "components/layout/MobileNavBar.tsx",
      "components/layout/FlightDeckBar.tsx",
      "components/layout/FlightDeckBar.module.css",
      "components/layout/FlightDeckTools.tsx",
      "components/layout/flightDeckModel.ts",
      "components/trade/QuickFillDrawer.tsx",
      "components/trade/QuickFillDrawer.module.css",
      "components/trade/useTradeJournal.ts",
      "components/layout/PrimaryNavRail.tsx",
      "components/shared/UnderlineTabs.tsx",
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
      /\bVWAP\b/i,
      /\bVBP\b/i,
      /\bSOP\b/i,
      /\bRolling 20D\b/i,
      /\bLIVE\b/,
      /\bIGNITE\b/,
      /\bBLEED\b/,
      /\bLAGGARD\b/,
      /\bStage 3\b/i,
      /\bSLOT\b/,
      /\bD3\b/,
      /\bTreemap\b/i,
      /\bMeoZ\b/i,
    ];

    for (const rel of newFiles) {
      const raw = readSrc(rel);
      expect(raw.split("\n").length, `${rel} should be < 500 lines`).toBeLessThan(500);

      expect(raw).not.toMatch(/dangerouslySetInnerHTML|\b(?:alert|confirm|prompt)\s*\(/);
      const withoutImports = raw
        .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?$/gm, "")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|\s)\/\/.*$/gm, "");
      const jsxTextMatches = Array.from(withoutImports.matchAll(/>([^<>{}\n]+)</g)).map((m) => m[1]);
      const stringLiteralMatches = Array.from(
        withoutImports.matchAll(/["'`]([^"'`\n]*(?:[\u4e00-\u9fff]| )[^"'`\n]*)["'`]/g)
      ).map((m) => m[1]);
      const userText = [...jsxTextMatches, ...stringLiteralMatches].join("\n");

      for (const re of forbidden) {
        expect(re.test(userText), `${rel} matched forbidden term ${re}`).toBe(false);
      }
    }
  });
});
