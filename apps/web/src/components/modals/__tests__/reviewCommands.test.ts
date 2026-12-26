import { describe, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { buildCnPaletteCommands } from "../commandPaletteCommands";

function createCommands() {
  const navigate = vi.fn();
  const setActiveView = vi.fn();
  const setChartLayoutMode = vi.fn();
  const setShowRiskSandbox = vi.fn();
  const openDrillModal = vi.fn();
  const toggleOpticTheme = vi.fn();
  const toggleFocusMode = vi.fn();
  const setShortcutsHelpOpen = vi.fn();
  const pushToast = vi.fn();

  const commands = buildCnPaletteCommands({
    opticTheme: "midnight",
    navigate,
    setActiveView,
    setChartLayoutMode,
    setShowRiskSandbox,
    openDrillModal,
    toggleOpticTheme,
    toggleFocusMode,
    setShortcutsHelpOpen,
    pushToast,
  } as Parameters<typeof buildCnPaletteCommands>[0]);

  return { commands, navigate, setActiveView };
}

describe("⌘K review command palette routes and dead-state cleanup", () => {
  it("routes all 6 review commands directly to active URL queries", () => {
    const { commands, navigate } = createCommands();
    const byId = new Map(commands.map((cmd) => [cmd.id, cmd]));

    const expected: Array<[string, string]> = [
      ["go-review", "/review?tab=overview"],
      ["go-signals", "/review?tab=signals"],
      ["go-lhb", "/review?tab=hotmoney&sub=lhb"],
      ["go-holdings", "/review?tab=hotmoney&sub=holdings"],
      ["go-seats", "/review?tab=hotmoney&sub=seats"],
      ["go-plan", "/trade?tab=plan"],
      ["go-echelon", "/theme?panel=echelon"],
      ["go-atlas", "/theme?panel=atlas"],
      ["go-intel", "/agent?tab=feed"],
      ["go-kol", "/agent?tab=kol"],
    ];

    for (const [id, url] of expected) {
      const cmd = byId.get(id);
      expect(cmd, `missing command ${id}`).toBeDefined();
      navigate.mockClear();
      cmd!.run();
      expect(navigate).toHaveBeenCalledWith(url);
    }
  });

  it("removes obsolete go-flow, go-noodle, and switch-us commands", () => {
    const { commands } = createCommands();
    const ids = commands.map((cmd) => cmd.id);
    expect(ids).not.toContain("go-flow");
    expect(ids).not.toContain("go-noodle");
    expect(ids).not.toContain("switch-us");
  });

  it("removes deprecated reviewLeftTab, reviewRightTab, and toggleReviewRight from terminal store", () => {
    const state = useTerminalStore.getState() as unknown as Record<string, unknown>;
    expect(state).not.toHaveProperty("reviewLeftTab");
    expect(state).not.toHaveProperty("reviewRightTab");
    expect(state).not.toHaveProperty("setReviewLeftTab");
    expect(state).not.toHaveProperty("setReviewRightTab");
    expect(state).not.toHaveProperty("toggleReviewRight");
  });
});
