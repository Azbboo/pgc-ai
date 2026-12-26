import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const WEB_SRC = resolve(__dirname, "../..");
const REPO_ROOT = resolve(WEB_SRC, "../../..");

function* walkProdSource(dir = ""): Generator<string> {
  for (const entry of readdirSync(join(WEB_SRC, dir), { withFileTypes: true })) {
    const rel = dir ? `${dir}/${entry.name}` : entry.name;
    if (entry.name === "__tests__" || /\.test\./.test(entry.name)) continue;
    if (entry.isDirectory()) yield* walkProdSource(rel);
    else if (/\.(?:tsx?|css)$/.test(entry.name)) yield rel;
  }
}

describe("Batch A2 regression: single FlightDeck navigation, legacy storage upgrade & PGC-B24 probes", () => {
  const storage = new Map<string, string>();

  beforeEach(() => {
    storage.clear();
    vi.resetModules();
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (k: string) => storage.get(k) ?? null,
        setItem: (k: string, v: string) => storage.set(k, v),
        removeItem: (k: string) => storage.delete(k),
      },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("removes classic sidebar files and eliminates all navMode branches from production source", () => {
    for (const removed of [
      "components/layout/ClassicNavRail.tsx",
      "components/layout/ClassicWorkbar.tsx",
      "components/layout/ClassicWorkbar.module.css",
      "components/layout/NavModeSwitch.tsx",
      "components/layout/navItems.ts",
      "components/theme/MarketSubnav.tsx",
    ]) {
      expect(existsSync(join(WEB_SRC, removed)), `${removed} should be deleted`).toBe(false);
    }

    const leaks: string[] = [];
    for (const rel of walkProdSource()) {
      const content = readFileSync(join(WEB_SRC, rel), "utf8");
      const lines = content.split("\n");
      lines.forEach((line, idx) => {
        // Allow only the explicit legacy-key cleanup lines inside useTerminalStore persist.merge
        if (rel === "stores/useTerminalStore.ts" && /^\s*delete\s+cleaned\.(?:navMode|navRailExpanded);/.test(line)) {
          return;
        }
        if (/\b(?:navMode|setNavMode|toggleNavMode|navRailExpanded|ClassicNavRail|ClassicWorkbar|NavModeSwitch|MarketSubnav|ClassicResearchNav)\b|data-nav-mode/.test(line)) {
          leaks.push(`${rel}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
    expect(leaks).toEqual([]);
  });

  it("silently migrates legacy localStorage containing navMode='classic' while preserving user preferences", async () => {
    storage.set(
      "pgc-ai-workstation-v4",
      JSON.stringify({
        state: {
          navMode: "classic",
          navRailExpanded: true,
          opticTheme: "amber",
          lastDarkTheme: "amber",
          fontLevel: "large",
          density: "compact",
          colorScheme: "green-up",
          activeSymbol: "300502.SZ",
        },
        version: 0,
      })
    );

    const { useTerminalStore } = await import("@/stores/useTerminalStore");
    await expect(useTerminalStore.persist.rehydrate()).resolves.toBeUndefined();
    const hydrated = useTerminalStore.getState() as unknown as Record<string, unknown>;
    expect(hydrated).toMatchObject({
      opticTheme: "amber",
      lastDarkTheme: "amber",
      fontLevel: "large",
      density: "compact",
      colorScheme: "green-up",
      activeSymbol: "300502.SZ",
    });
    expect("navMode" in hydrated).toBe(false);
    expect("navRailExpanded" in hydrated).toBe(false);

    // Subsequent persistence writes clean schema without retired keys
    useTerminalStore.setState({ density: "relaxed" });
    const savedRaw = storage.get("pgc-ai-workstation-v4");
    expect(savedRaw).toBeTruthy();
    const saved = JSON.parse(savedRaw!).state as Record<string, unknown>;
    expect(saved.density).toBe("relaxed");
    expect(saved.opticTheme).toBe("amber");
    expect(saved.fontLevel).toBe("large");
    expect("navMode" in saved).toBe(false);
    expect("navRailExpanded" in saved).toBe(false);
  });

  it("verifies PGC-B24 & R1 E2E guards in desk.py, lifecycle.py, workbench.py and dialog_audit.py", () => {
    const desk = readFileSync(resolve(REPO_ROOT, "tests/e2e/journeys/desk.py"), "utf8");
    expect(desk).toContain("def dismiss_onboarding");
    expect(desk).toContain("欢迎使用 PGC 看盘台");
    expect(desk).toContain("跳过引导");
    expect(desk).toContain("self.dismiss_onboarding()");

    const lifecycle = readFileSync(resolve(REPO_ROOT, "tests/e2e/journeys/lifecycle.py"), "utf8");
    expect(lifecycle).toContain('"/ws/us/options" not in counts["socketChannels"]');
    expect(lifecycle).toContain('"/ws/us/options" not in counts.get("seenChannels", [])');
    expect(lifecycle).toContain("d.dismiss_onboarding(");

    const workbench = readFileSync(resolve(REPO_ROOT, "tests/e2e/journeys/workbench.py"), "utf8");
    expect(workbench).not.toContain('d.btn("切换为经典侧栏").click()');
    expect(workbench).not.toContain("切换为时间轨导航");
    expect(workbench).not.toContain('"data-nav-mode", "classic"');
    expect(workbench).toContain('assert root.get_attribute("data-nav-mode") is None');
    expect(workbench).toContain("d.dismiss_onboarding(");

    const dialogAudit = readFileSync(resolve(REPO_ROOT, "tests/e2e/helpers/dialog_audit.py"), "utf8");
    expect(dialogAudit).toContain("def find_native_dialog_calls");
    expect(dialogAudit).toContain("def _is_function_expression");
    expect(dialogAudit).toContain("fn_expr_body_decls");
  });
});
