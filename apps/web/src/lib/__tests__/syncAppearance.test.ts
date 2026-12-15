import { afterEach, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { syncAppearance } from "../syncAppearance";

afterEach(() => {
  vi.unstubAllGlobals();
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

it("applies every theme and skin choice before layout, then waits two frames from the last change", () => {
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
  expect(attrs.get("data-optic")).toBe("oled");
  advance();
  actions.toggleOpticTheme();
  expect(attrs.get("data-optic")).toBe("daylight");
  actions.setVisualStyle("frosted");
  actions.toggleVisualStyle();
  expect(attrs.get("data-style")).toBe("precision");
  syncAppearance("daylight", "precision");
  expect(layouts).toHaveBeenCalledTimes(4);
  advance();
  expect(attrs.get("data-theme-switching")).toBe("true");
  advance();
  expect(attrs.has("data-theme-switching")).toBe(false);
  expect(frames.size).toBe(0);
});

it("supports server rendering without a document", () => {
  expect(() => syncAppearance("oled", "precision")).not.toThrow();
});
