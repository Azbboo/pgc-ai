import fs from "node:fs";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { VIEW_LABELS, viewToPath } from "@/lib/routes";
import { CN_NAV_ITEMS, US_NAV_ITEMS } from "../navItems";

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

  it("defines unique CN_NAV_ITEMS (7) and US_NAV_ITEMS (5) mapped to valid routes & VIEW_LABELS", () => {
    expect(CN_NAV_ITEMS.map((item) => item.id)).toEqual([
      "watch",
      "theme",
      "screener",
      "agent",
      "intel",
      "trade",
      "review",
    ]);
    expect(US_NAV_ITEMS.map(({ keyHint, id }) => [keyHint, viewToPath(id)])).toEqual([
      ["1", "/us/options"],
      ["2", "/us/flow"],
      ["3", "/us/lab"],
      ["4", "/us/stocks"],
      ["5", "/us/review"],
    ]);

    for (const group of [CN_NAV_ITEMS, US_NAV_ITEMS]) {
      const ids = new Set(group.map((x) => x.id));
      const keys = new Set(group.map((x) => x.keyHint));
      expect(ids.size).toBe(group.length);
      expect(keys.size).toBe(group.length);

      for (const item of group) {
        const routePath = viewToPath(item.id);
        expect(routePath.startsWith("/")).toBe(true);
        expect(Boolean(VIEW_LABELS[item.id])).toBe(true);
        expect(item.label.length).toBeGreaterThan(0);
        expect(item.shortLabel.length).toBeGreaterThan(0);
      }
    }
  });

  it("两种导航共用唯一的工作标签容器，标签按需出现", () => {
    const shell = readSrc("components/layout/TerminalShell.tsx");
    expect(shell.match(/<WorkspaceTabs>/g)).toHaveLength(1);
    expect(shell).toContain("<PrimaryNavRail tabToolsRef={setTabToolsHost}");
    expect(shell).toMatch(/<WorkspaceTabs>[\s\S]*<FlightDeckBar[\s\S]*<ClassicWorkbar[\s\S]*<\/WorkspaceTabs>/);
    expect(shell).toContain("root.dataset.navMode = navMode");
    expect(shell).toContain("<QuickFillDrawer");
    expect(readSrc("components/layout/WorkspaceTabs.tsx")).toContain("items.length > 1");
    expect(readSrc("components/layout/PrimaryNavRail.tsx")).toContain('href: "/echelon"');
    expect(readSrc("components/layout/PrimaryNavRail.tsx").split("\n").length).toBeLessThan(260);
    expect(readSrc("app/workspace.css")).not.toContain("主视图导航栏");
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
      "components/layout/navItems.ts",
      "components/layout/ClassicNavRail.tsx",
      "components/layout/ClassicWorkbar.tsx",
      "components/layout/ClassicWorkbar.module.css",
      "components/layout/MobileNavBar.tsx",
      "components/layout/NavModeSwitch.tsx",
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
