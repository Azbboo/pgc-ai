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

import { useTerminalStore } from "@/stores/useTerminalStore";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

describe("Unified PrimaryNavRail, UnderlineTabs & slim TopWorkstationBar", () => {
  beforeEach(() => {
    useTerminalStore.getState().setNavRailExpanded(false);
  });

  it("defines unique CN_NAV_ITEMS (6) and US_NAV_ITEMS (5) mapped to valid routes & VIEW_LABELS", () => {
    expect(CN_NAV_ITEMS.map((item) => item.id)).toEqual([
      "watch",
      "theme",
      "screener",
      "agent",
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

  it("toggles and sets navRailExpanded cleanly in useTerminalStore", () => {
    expect(useTerminalStore.getState().navRailExpanded).toBe(false);
    useTerminalStore.getState().toggleNavRail();
    expect(useTerminalStore.getState().navRailExpanded).toBe(true);
    useTerminalStore.getState().toggleNavRail();
    expect(useTerminalStore.getState().navRailExpanded).toBe(false);
    useTerminalStore.getState().setNavRailExpanded(true);
    expect(useTerminalStore.getState().navRailExpanded).toBe(true);
  });

  it("removes top-bar view-switcher buttons and keeps new navigation components under 500 lines & jargon-free", () => {
    const topbar = readSrc("components/layout/TopWorkstationBar.tsx");
    expect(topbar).not.toContain('aria-label="主视图切换"');

    const newFiles = [
      "components/layout/navItems.ts",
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
