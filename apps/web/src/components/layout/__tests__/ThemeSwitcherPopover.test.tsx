import React, { useState } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OPTIC_THEMES, THEME_META } from "@/lib/themeRegistry";
import { ThemeCards } from "../ThemeCards";
import { ThemeSwitcherPopover } from "../ThemeSwitcherPopover";

vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return { ...actual, useState: vi.fn(actual.useState) };
});

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, snapshot) => snapshot());
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// The suite uses the Node renderer. Replay the handlers captured from the
// actual buttons and render again with the latest store snapshot.
function renderSwitcher(open: boolean) {
  const change = vi.fn();
  vi.mocked(useState).mockImplementationOnce(() => [open, change]);
  const elements = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<ThemeSwitcherPopover />);
  const calls = [...elements.mock.calls];
  elements.mockRestore();
  const buttons = calls.filter(([tag]) => tag === "button").map(([, props, ...children]) => {
    const button = props as { "aria-label"?: string; onClick: () => void; ref?: React.RefObject<unknown> };
    return { ...button, label: button["aria-label"] ?? renderToStaticMarkup(<>{children}</>) };
  });
  const wrapper = calls.find(([tag, props]) => tag === "div" && props && "onKeyDown" in props)?.[1] as {
    ref: React.RefObject<{ contains: (element: unknown) => boolean }>;
    onPointerDownCapture: () => void;
    onMouseDownCapture: () => void;
    onKeyDown: (event: { key: string; stopPropagation: () => void; preventDefault: () => void }) => void;
    onBlur: (event: { currentTarget: { contains: () => boolean }; relatedTarget: EventTarget | null }) => void;
  };
  const section = calls.find(([tag]) => tag === "section")?.[1] as {
    onClickCapture: (event: { target: { closest: (selector: string) => unknown } }) => void;
  };
  const focus = vi.fn();
  const trigger = buttons.find((button) => button["aria-label"] === "切换看盘主题");
  if (trigger?.ref) trigger.ref.current = { focus };
  return {
    html, change, focus, wrapper, section,
    click(label: string) {
      const target = buttons.find((button) => button.label.includes(label));
      expect(target, label).toBeDefined();
      target!.onClick();
    },
  };
}

it("色盘展开后显示深浅七套主题，点击立即预览并记住上次选择", () => {
  const closed = renderSwitcher(false);
  expect(closed.html).toContain('aria-expanded="false"');
  expect(closed.html).not.toContain("pgc-theme-card");
  closed.click("切换看盘主题");
  expect(closed.change.mock.calls[0][0](false)).toBe(true);

  const panel = renderSwitcher(true);
  expect(panel.html).toContain('aria-expanded="true"');
  for (const name of ["午夜暗房", "纯黑战情", "暗金殿堂", "工业控台", "冰川悬浮", "暖宣报刊", "影青玉瓷", "跟随系统明暗"]) {
    expect(panel.html).toContain(name);
  }
  panel.click("暗金殿堂");
  expect(useTerminalStore.getState().opticTheme).toBe("amber");
  panel.click("工业控台");
  expect(useTerminalStore.getState()).toMatchObject({ opticTheme: "console", lastDarkTheme: "console" });
  expect(renderSwitcher(true).html).toContain('aria-label="工业控台" aria-pressed="true" title="碳灰仪器"');
  panel.click("暖宣报刊");
  expect(useTerminalStore.getState().opticTheme).toBe("paper");
  renderSwitcher(true).click("切至深色");
  expect(useTerminalStore.getState().opticTheme).toBe("console");
  renderSwitcher(true).click("切至浅色");
  expect(useTerminalStore.getState().opticTheme).toBe("paper");
});

it.each(["settings", "onboarding", "popover"] as const)("%s 七张预览卡按四深三浅分组并保持精确的按钮名称", (variant) => {
  const html = renderToStaticMarkup(<ThemeCards variant={variant} />);
  const [, dark, light] = html.split(/(?:深色|浅色)材质<\/legend>/);
  expect(html.indexOf("深色材质")).toBeLessThan(html.indexOf("浅色材质"));
  expect(dark.match(/class="pgc-theme-card /g)).toHaveLength(4);
  expect(light.match(/class="pgc-theme-card /g)).toHaveLength(3);
  expect(dark).toContain("grid-cols-2");
  expect(light).toContain("grid-cols-2");
  expect(dark.includes("sm:grid-cols-4")).toBe(variant !== "popover");
  expect(light.includes("sm:grid-cols-3")).toBe(variant !== "popover");
  expect(html.match(/class="pgc-theme-card /g)).toHaveLength(7);
  expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
  const cards = html.match(/<button\b[^>]*>.*?<\/button>/gs) ?? [];
  OPTIC_THEMES.forEach((id, index) => {
    const { name, shortDesc, swatch, preview, craftTag } = THEME_META[id];
    const card = cards[index];
    expect(card).toContain(`aria-label="${name}"`);
    expect(card).toContain(shortDesc);
    expect(card).toContain(craftTag);
    expect(shortDesc + craftTag).not.toMatch(/\d+px/i);
    expect(card).toContain("h-[24px] w-[32px]");
    expect(card).toContain(">Aa<");
    expect(card).toContain(`border-radius:${preview.radius}${preview.radius ? "px" : ""}`);
    for (const color of [swatch.app, swatch.panel, swatch.control]) expect(card).toContain("background-color:" + color);
    const serif = id === "amber" || id === "paper";
    expect(card.includes("font-family:var(--font-serif-display)")).toBe(serif);
    expect(card.includes("font-family:var(--font-mono)")).toBe(id === "oled" || id === "console");
    expect(card.includes("border-top-color:")).toBe(serif || id === "console");
    expect(card.includes("box-shadow:")).toBe(["amber", "console", "daylight", "celadon"].includes(id));
    if (id === "console") {
      expect(card).toContain("border-top-color:#cbd5e1");
      expect(card).toContain("碳灰金属仪表");
      expect(card).toContain("border-radius:2px");
    }
  });
});

it("切换七种材质保持色盘打开，暗金殿堂以暖象牙白和琥珀金显示", () => {
  const panel = renderSwitcher(true);
  expect(panel.html).not.toMatch(/界面风格|极简磨砂|光学暗房|深海静蓝|钛灰极客/);
  expect(panel.html).toContain("max-w-[calc(100vw-16px)]");
  for (const id of OPTIC_THEMES) {
    panel.click(THEME_META[id].name);
    expect(useTerminalStore.getState()).toMatchObject({ opticTheme: id, visualStyle: "precision" });
  }
  expect(panel.change).not.toHaveBeenCalled();
  panel.click("暗金殿堂");
  const trigger = renderSwitcher(true).html.split("</button>")[0];
  expect(trigger).toContain("background:#f59e0b");
  expect(trigger).toContain("background:#f6f1e6");
});

it("WebKit 内部按钮按下先失焦时仍能点击切换主题", () => {
  const panel = renderSwitcher(true);
  panel.wrapper.onPointerDownCapture();
  panel.wrapper.onMouseDownCapture();
  panel.wrapper.onBlur({ currentTarget: { contains: () => false }, relatedTarget: null });
  expect(panel.change).not.toHaveBeenCalled();
  panel.click("暖宣报刊");
  expect(useTerminalStore.getState().opticTheme).toBe("paper");
  expect(panel.focus).not.toHaveBeenCalled();
});

it.each(["Escape", "Tab"])("WebKit 直接点复选框后恢复输入焦点，再按 %s 正常关闭", (key) => {
  const panel = renderSwitcher(true);
  const doc = { activeElement: { tagName: "BODY" } };
  vi.stubGlobal("document", doc);
  const input = {
    tagName: "INPUT",
    focus: vi.fn(() => { doc.activeElement = input; }),
    click: vi.fn(),
    closest: (selector: string): unknown => selector.split(/,\s*/).includes("input") ? input : null,
  };
  panel.wrapper.ref.current = { contains: (element) => element === input };
  panel.section.onClickCapture({ target: input });
  expect(doc.activeElement).toBe(input);
  expect(input.focus).toHaveBeenCalledWith({ preventScroll: true });
  expect(input.click).not.toHaveBeenCalled();
  expect(panel.change).not.toHaveBeenCalled();
  expect(panel.focus).not.toHaveBeenCalled();

  const event = { key, preventDefault: vi.fn(), stopPropagation: vi.fn() };
  panel.wrapper.onKeyDown(event);
  if (key === "Tab") {
    expect(event.preventDefault).not.toHaveBeenCalled();
    expect(panel.change).not.toHaveBeenCalled();
    panel.wrapper.onBlur({ currentTarget: { contains: () => false }, relatedTarget: new EventTarget() });
    expect(panel.focus).not.toHaveBeenCalled();
  } else {
    expect(panel.focus).toHaveBeenCalledTimes(1);
    expect(panel.focus).toHaveBeenCalledWith({ preventScroll: true });
  }
  expect(panel.change).toHaveBeenCalledWith(false);
});

it("点击色盘空白处仅在焦点已离开时回焦触发按钮", () => {
  const panel = renderSwitcher(true);
  vi.stubGlobal("document", { activeElement: { tagName: "BODY" } });
  const target = { closest: () => null };
  panel.wrapper.ref.current = { contains: () => true };
  panel.section.onClickCapture({ target });
  expect(panel.focus).not.toHaveBeenCalled();
  panel.wrapper.ref.current = { contains: () => false };
  panel.section.onClickCapture({ target });
  expect(panel.focus).toHaveBeenCalledWith({ preventScroll: true });
  expect(panel.change).not.toHaveBeenCalled();
});

it("焦点在色盘内移动时保持展开，移出时收起且不抢焦点", () => {
  const panel = renderSwitcher(true);
  const key = { key: "Tab", preventDefault: vi.fn(), stopPropagation: vi.fn() };
  panel.wrapper.onKeyDown(key);
  expect(key.preventDefault).not.toHaveBeenCalled();
  panel.wrapper.onBlur({ currentTarget: { contains: () => true }, relatedTarget: new EventTarget() });
  expect(panel.change).not.toHaveBeenCalled();
  panel.wrapper.onBlur({ currentTarget: { contains: () => false }, relatedTarget: new EventTarget() });
  expect(panel.change).toHaveBeenCalledWith(false);
  expect(panel.focus).not.toHaveBeenCalled();
});

it("Escape 关闭色盘并仅一次将焦点还给触发按钮", () => {
  const panel = renderSwitcher(true);
  const key = { key: "Escape", preventDefault: vi.fn(), stopPropagation: vi.fn() };
  panel.wrapper.onKeyDown(key);
  expect(key.stopPropagation).toHaveBeenCalled();
  expect(key.preventDefault).toHaveBeenCalled();
  expect(panel.change).toHaveBeenCalledWith(false);
  expect(panel.focus).toHaveBeenCalledTimes(1);
  expect(panel.focus).toHaveBeenCalledWith({ preventScroll: true });
});
