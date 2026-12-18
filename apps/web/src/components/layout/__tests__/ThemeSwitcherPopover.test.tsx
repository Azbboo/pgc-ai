import React, { useState } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTerminalStore } from "@/stores/useTerminalStore";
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

it("色盘展开后显示深浅八套主题，点击立即预览并记住上次选择", () => {
  const closed = renderSwitcher(false);
  expect(closed.html).toContain('aria-expanded="false"');
  expect(closed.html).not.toContain("深色夜盘");
  closed.click("切换看盘主题");
  expect(closed.change.mock.calls[0][0](false)).toBe(true);

  const panel = renderSwitcher(true);
  expect(panel.html).toContain('aria-expanded="true"');
  for (const name of ["深色夜盘", "午夜暗房", "纯黑夜盘", "暗金终端", "深海静蓝", "钛灰极客",
    "浅色日间", "冰川日光", "金融暖纸", "青瓷护眼", "跟随系统明暗"]) {
    expect(panel.html).toContain(name);
  }
  panel.click("暗金终端");
  expect(useTerminalStore.getState().opticTheme).toBe("amber");
  panel.click("金融暖纸");
  expect(useTerminalStore.getState().opticTheme).toBe("paper");
  renderSwitcher(true).click("切至深色");
  expect(useTerminalStore.getState().opticTheme).toBe("amber");
  renderSwitcher(true).click("切至浅色");
  expect(useTerminalStore.getState().opticTheme).toBe("paper");
});

it("切换两种皮肤，保持色盘打开", () => {
  const panel = renderSwitcher(true);
  panel.click("极简磨砂");
  expect(useTerminalStore.getState().visualStyle).toBe("frosted");
  panel.click("光学暗房");
  expect(useTerminalStore.getState().visualStyle).toBe("precision");
  expect(panel.change).not.toHaveBeenCalled();
});

it("暗金终端在顶栏与色卡均显示琥珀金和暖象牙白", () => {
  useTerminalStore.getState().setOpticTheme("amber");
  const { html } = renderSwitcher(true);
  const buttons = html.match(/<button\b[^>]*>.*?<\/button>/gs) ?? [];
  const trigger = buttons.find((button) => button.includes('aria-label="切换看盘主题"'));
  const card = buttons.find((button) => button.includes(">暗金终端<"));
  expect(trigger).toContain("background:#f59e0b");
  expect(trigger).toContain("background:#f5f1e8");
  expect(card).toContain("background-color:#f59e0b");
  expect(card).toContain("background-color:#f5f1e8");
});

it("WebKit 内部按钮按下先失焦时仍能点击切换主题", () => {
  const panel = renderSwitcher(true);
  panel.wrapper.onPointerDownCapture();
  panel.wrapper.onMouseDownCapture();
  panel.wrapper.onBlur({ currentTarget: { contains: () => false }, relatedTarget: null });
  expect(panel.change).not.toHaveBeenCalled();
  panel.click("金融暖纸");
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
