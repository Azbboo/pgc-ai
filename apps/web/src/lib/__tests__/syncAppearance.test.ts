import React, { useLayoutEffect } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { useAppearanceSync } from "@/hooks/useAppearanceSync";
import { afterEach, expect, it, vi } from "vitest";
import { createJSONStorage } from "zustand/middleware";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { DARK_THEMES, LIGHT_THEMES, OPTIC_THEMES, getThemeTone } from "../themeRegistry";
import { syncAppearance } from "../syncAppearance";

vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(),
  useLayoutEffect: vi.fn(),
}));

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

it("applies theme and scheme changes before layout, then waits two frames from the last change", () => {
  const attrs = new Map<string, string>();
  const frames = new Map<number, () => void>();
  const layouts = vi.fn();
  let id = 0;
  const root = {
    setAttribute(key: string, value: string) {
      if (key !== "data-theme-switching") expect(attrs.get("data-theme-switching")).toBe("true");
      attrs.set(key, value);
    },
    getAttribute: (key: string) => attrs.get(key),
    removeAttribute: (key: string) => attrs.delete(key),
    get offsetHeight() { layouts(); return 24; },
  };
  vi.stubGlobal("document", { documentElement: root });
  vi.stubGlobal("requestAnimationFrame", (frame: () => void) => { frames.set(++id, frame); return id; });
  vi.stubGlobal("cancelAnimationFrame", (key: number) => frames.delete(key));
  function advance() {
    expect(frames.size).toBe(1);
    const [frame] = frames.values();
    frames.clear();
    frame();
  }
  const actions = useTerminalStore.getState();
  actions.setOpticTheme("oled");
  expect(attrs.get("data-tone")).toBe("dark");
  expect(attrs.get("data-optic")).toBe("oled");
  advance();
  actions.toggleOpticTheme();
  expect(attrs.get("data-optic")).toBe("daylight");
  expect(attrs.get("data-tone")).toBe("light");
  actions.toggleColorScheme();
  expect(attrs.get("data-color-scheme")).toBe("green-up");
  syncAppearance("daylight", "frosted");
  expect(attrs.get("data-style")).toBe("precision");
  syncAppearance("daylight", "precision");
  expect(layouts).toHaveBeenCalledTimes(3);
  advance();
  expect(attrs.get("data-theme-switching")).toBe("true");
  advance();
  expect(attrs.has("data-theme-switching")).toBe(false);
  expect(frames.size).toBe(0);
});

it("supports server rendering without a document", () => {
  expect(() => syncAppearance("oled", "precision")).not.toThrow();
});

it.each(OPTIC_THEMES)("%s 在首次布局前写好主题和基调，忽略旧磨砂覆盖并补全基调", (theme) => {
  const attrs = new Map<string, string>();
  const root = {
    getAttribute: (key: string) => attrs.get(key),
    setAttribute: (key: string, value: string) => attrs.set(key, value),
    removeAttribute: (key: string) => attrs.delete(key),
    get offsetHeight() {
      expect(attrs.get("data-theme-switching")).toBe("true");
      expect(attrs.get("data-optic")).toBe(theme);
      expect(attrs.get("data-tone")).toBe(getThemeTone(theme));
      return 24;
    },
  };
  vi.stubGlobal("document", { documentElement: root });
  syncAppearance(theme, "frosted", "green-up");
  expect(attrs.get("data-style")).toBe("precision");
  expect(attrs.get("data-color-scheme")).toBe("green-up");
  expect(attrs.get("data-tone")).toBe(getThemeTone(theme));
  attrs.delete("data-tone");
  syncAppearance(undefined, "frosted");
  expect(attrs.get("data-tone")).toBe(getThemeTone(theme));
  expect(attrs.has("data-theme-switching")).toBe(false);
});

const themePairs = DARK_THEMES.flatMap((dark) => LIGHT_THEMES.map((light) => [dark, light] as const));

it.each(themePairs)("%s 与 %s 跟随系统，手选后忽略残留事件并清理监听", (dark, light) => {
  const attrs = new Map<string, string>();
  vi.stubGlobal("document", { documentElement: {
    getAttribute: (key: string) => attrs.get(key),
    setAttribute: (key: string, value: string) => attrs.set(key, value),
    removeAttribute: (key: string) => attrs.delete(key),
  } });
  const pref = { matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() };
  const matchMedia = vi.fn(() => pref);
  vi.stubGlobal("window", { matchMedia });
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, snapshot) => snapshot());
  useTerminalStore.setState({
    followSystem: true, lastLightTheme: light, lastDarkTheme: dark,
    opticTheme: dark, visualStyle: "frosted", colorScheme: "green-up",
  });
  function Entry() {
    useAppearanceSync();
    return null;
  }
  const layout = vi.mocked(useLayoutEffect);
  layout.mockClear();
  renderToStaticMarkup(React.createElement(Entry));
  const cleanups = layout.mock.calls.map(([effect]) => effect());
  expect(attrs.get("data-style")).toBe("precision");
  expect(attrs.get("data-optic")).toBe(light);
  expect(attrs.get("data-tone")).toBe("light");
  expect(attrs.get("data-color-scheme")).toBe("green-up");
  expect(matchMedia).toHaveBeenCalledWith("(prefers-color-scheme: dark)");
  expect(useTerminalStore.getState().opticTheme).toBe(light);
  const change = pref.addEventListener.mock.calls[0][1];
  pref.matches = true;
  change();
  expect(useTerminalStore.getState().opticTheme).toBe(dark);
  expect(attrs.get("data-optic")).toBe(dark);
  expect(attrs.get("data-tone")).toBe("dark");
  useTerminalStore.getState().setOpticTheme("oled");
  pref.matches = false;
  change();
  expect(useTerminalStore.getState().opticTheme).toBe("oled");
  cleanups.forEach((cleanup) => cleanup?.());
  expect(pref.removeEventListener).toHaveBeenCalledWith("change", change);
  layout.mockClear();
  renderToStaticMarkup(React.createElement(Entry));
  layout.mock.calls.forEach(([effect]) => effect());
  expect(matchMedia).toHaveBeenCalledTimes(1);
});

it.each(themePairs)("%s 与 %s 手动选择退出跟随系统，记住并持久化上次深浅主题", (dark, light) => {
  useTerminalStore.setState({ followSystem: true });
  const { setOpticTheme, toggleOpticTheme } = useTerminalStore.getState();
  setOpticTheme(dark);
  setOpticTheme(light);
  const saved = useTerminalStore.persist.getOptions().partialize?.(useTerminalStore.getState());
  expect(saved).toMatchObject({ lastDarkTheme: dark, lastLightTheme: light, opticTheme: light, followSystem: false });
  for (const theme of [dark, light, dark]) {
    toggleOpticTheme();
    expect(useTerminalStore.getState().opticTheme).toBe(theme);
  }
});

it.each([
  [{ opticTheme: "paper", followSystem: "false" }, "paper", "midnight", "paper"],
  [{ opticTheme: "paper", followSystem: true }, "paper", "midnight", "paper"],
  [{ opticTheme: "constructor", lastDarkTheme: "paper", lastLightTheme: null }, "midnight", "midnight", "daylight"],
  [{ opticTheme: null, lastDarkTheme: "abyss", lastLightTheme: "paper" }, "midnight", "midnight", "paper"],
  [{ opticTheme: "invalid", lastDarkTheme: "slate", lastLightTheme: "celadon" }, "midnight", "oled", "celadon"],
  [{ opticTheme: "abyss", visualStyle: "frosted", lastLightTheme: "celadon" }, "midnight", "midnight", "celadon"],
  [{ opticTheme: "daylight", lastDarkTheme: "slate", visualStyle: "frosted" }, "daylight", "oled", "daylight"],
  [{ opticTheme: "paper", lastDarkTheme: "abyss" }, "paper", "midnight", "paper"],
  [{ opticTheme: "oled", lastLightTheme: "slate" }, "oled", "oled", "daylight"],
  [{ opticTheme: "oled" }, "oled", "oled", "daylight"],
  [{ opticTheme: "console", lastLightTheme: "celadon" }, "console", "console", "celadon"],
  [{ opticTheme: "daylight", followSystem: true, lastDarkTheme: "console" }, "daylight", "console", "daylight"],
  [{ opticTheme: "celadon", lastDarkTheme: "amber" }, "celadon", "amber", "celadon"],
  [{ opticTheme: "slate", lastLightTheme: "abyss" }, "oled", "oled", "daylight"],
] as const)("恢复本机主题时兼容旧记录并校验异常值 %j", async (saved, opticTheme, lastDarkTheme, lastLightTheme) => {
  const { persist } = useTerminalStore;
  const { storage } = persist.getOptions();
  try {
    persist.setOptions({ storage: createJSONStorage(() => ({
      getItem: () => JSON.stringify({ state: saved }),
      setItem: vi.fn(),
      removeItem: vi.fn(),
    })) });
    await persist.rehydrate();
    expect(useTerminalStore.getState()).toMatchObject({
      opticTheme, lastDarkTheme, lastLightTheme, visualStyle: "precision",
      followSystem: "followSystem" in saved && saved.followSystem === true,
    });
  } finally {
    persist.setOptions({ storage });
  }
});
