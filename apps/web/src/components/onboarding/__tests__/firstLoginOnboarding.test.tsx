import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  isOnboardingCompleted, markOnboardingCompleted, ONBOARDING_STORAGE_PREFIX, resetOnboardingCompleted,
} from "@/lib/onboardingState";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { DeskSpotlightTour } from "../DeskSpotlightTour";
import { WorkbenchCalibrateModal } from "../WorkbenchCalibrateModal";
import { placeCard, visibleTarget } from "../spotlightGeometry";

// Render portal children in the Node renderer. Radix routes Escape and Close
// through the same onOpenChange callback. Browser tests exercise the focus trap.
const dialog = vi.hoisted(() => ({ onOpenChange: (_open: boolean) => {} }));
vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ children, onOpenChange }: React.PropsWithChildren<typeof dialog>) => {
    dialog.onOpenChange = onOpenChange;
    return children;
  },
  Portal: ({ children }: React.PropsWithChildren) => children,
  Overlay: () => null,
  Content: "section",
  Title: "h2",
  Description: "p",
  Close: "button",
}));

const state = useTerminalStore.getState;
const source = (name: string) => readFileSync(resolve(__dirname, "../../", name + ".tsx"), "utf8");
const storage = new Map<string, string>();

beforeEach(() => {
  storage.clear();
  vi.stubGlobal("React", React);
  vi.stubGlobal("window", { localStorage: {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  } });
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, snapshot) => snapshot());
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

afterEach(() => {
  performLocalLogout();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function signIn(userId: string) {
  useAuthStore.getState().setAuth({ user_id: userId, role: "member", username: "member", display_name: "甲" }, "test");
}

// Capture handlers from the rendered component without a browser DOM dependency.
function renderStage() {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(state().onboardingStage === "tour" ? <DeskSpotlightTour /> : <WorkbenchCalibrateModal />);
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button").map(([, props, ...children]) => ({
    label: renderToStaticMarkup(<>{children}</>),
    click: (props as { onClick?: () => void }).onClick,
  }));
  spy.mockRestore();
  return {
    html,
    click(text: string) {
      const match = buttons.find(({ label }) => label.includes(text));
      expect(match?.click, text).toBeTypeOf("function");
      match?.click?.();
    },
  };
}

describe("首次登录两阶段引导", () => {
  it("隔离账号，游客不写入完成标记，重置只影响指定账号", () => {
    state().startOnboarding();
    state().closeOnboarding();
    expect(storage.size).toBe(0);
    markOnboardingCompleted("user_a");
    expect(storage.get(ONBOARDING_STORAGE_PREFIX + "user_a")).toBe("1");
    expect(isOnboardingCompleted("user_a")).toBe(true);
    expect(isOnboardingCompleted("user_b")).toBe(false);
    markOnboardingCompleted("user_b");
    resetOnboardingCompleted("user_a");
    expect(isOnboardingCompleted("user_a")).toBe(false);
    expect(isOnboardingCompleted("user_b")).toBe(true);
  });

  it("存储被禁用或服务端渲染时仍可跳过", () => {
    for (const env of [undefined, { get localStorage() { throw new Error("blocked"); } }]) {
      vi.stubGlobal("window", env);
      state().startOnboarding();
      state().closeOnboarding("user_a");
      expect(state().onboardingStage).toBe("idle");
      expect(isOnboardingCompleted("user_a")).toBe(false);
      expect(() => resetOnboardingCompleted("user_a")).not.toThrow();
    }
  });

  it("定轨即时更新三项偏好，四步导览支持前进、回退和完成", () => {
    signIn("user_a");
    state().startOnboarding();
    expect(state().onboardingStage).toBe("calibrate");
    renderStage().click("经典侧栏");
    expect(state().navMode).toBe("classic");
    const stage = renderStage();
    expect(stage.html.match(/class="pgc-theme-card /g)).toHaveLength(7);
    expect(stage.html).toContain("sm:grid-cols-4");
    expect(stage.html).toContain("sm:grid-cols-3");
    expect(stage.html).not.toMatch(/深海静蓝|钛灰极客|极简磨砂|光学暗房/);
    for (const name of ["午夜暗房", "纯黑战情", "暗金殿堂", "工业控台", "冰川悬浮", "暖宣报刊", "影青玉瓷"]) {
      expect(stage.html).toContain(name);
    }
    stage.click("暗金殿堂");
    expect(state()).toMatchObject({ opticTheme: "amber", lastDarkTheme: "amber" });
    renderStage().click("冰川悬浮");
    expect(state().opticTheme).toBe("daylight");
    renderStage().click("绿涨红跌");
    expect(state().colorScheme).toBe("green-up");
    renderStage().click("进入 4 步实盘导览");
    expect(state()).toMatchObject({ onboardingStage: "tour", onboardingStep: 0 });
    expect(renderStage().html).toContain("经典左侧导航栏");
    expect(renderStage().html).not.toContain("上一步");
    renderStage().click("下一步 (2/4)");
    expect(state().onboardingStep).toBe(1);
    renderStage().click("上一步");
    expect(state().onboardingStep).toBe(0);
    for (let i = 1; i <= 3; i++) {
      renderStage().click("下一步");
      expect(state().onboardingStep).toBe(i);
    }
    expect(isOnboardingCompleted("user_a")).toBe(false);
    renderStage().click("完成并开始看盘");
    expect(state()).toMatchObject({ onboardingStage: "idle", onboardingStep: 0, onboardingDismissed: true });
    expect(state().toasts.at(-1)?.tone).toBe("success");
    expect(isOnboardingCompleted("user_a")).toBe(true);
    expect(isOnboardingCompleted("user_b")).toBe(false);
  });

  it("Escape 触发对话框关闭，退出登录清空进度，持久化仅保留旧帮助标记", () => {
    signIn("user_a");
    state().startOnboarding("tour");
    expect(renderStage().html).toContain("活体交易日时间轨");
    dialog.onOpenChange(false);
    expect(isOnboardingCompleted("user_a")).toBe(true);
    expect(state().onboardingStage).toBe("idle");
    state().setOnboardingStage("tour", 2);
    const saved = useTerminalStore.persist.getOptions().partialize?.(state());
    expect(saved).not.toHaveProperty("onboardingStage");
    expect(saved).not.toHaveProperty("onboardingStep");
    expect(saved).toMatchObject({ onboardingDismissed: true });
    performLocalLogout();
    expect(state()).toMatchObject({ onboardingStage: "idle", onboardingStep: 0 });
  });

  it("两个常驻入口都允许手动重温，导航与桌面控件具备真实锚点", () => {
    const menu = source("layout/TopWorkstationBar");
    const help = source("layout/BetaOnboardingBanner");
    expect(menu).toContain("重温新手引导");
    expect(help).toContain("启动互动引导（定轨 + 4 步聚光灯）");
    for (const entry of [menu, help]) expect(entry).toContain('startOnboarding("calibrate")');
    for (const file of ["FlightDeckBar", "ClassicNavRail"]) expect(source("layout/" + file)).toContain('data-tour="nav-rail"');
    for (const file of ["FlightDeckBar", "ClassicWorkbar"]) expect(source("layout/" + file)).toContain('data-tour="quick-fill"');
    expect(source("workstation/ChartControls")).toContain('data-tour="tactical-chart"');
    expect(source("workstation/RightCopilotPane")).toContain('data-tour="copilot-pane"');
  });

  it("隐藏目标居中，四个方向避让并保留 12px 边距", () => {
    const viewport = { width: 390, height: 844 };
    const card = { width: 340, height: 200 };
    expect(visibleTarget({ left: 0, top: 0, bottom: 0, right: 0 }, viewport)).toBeNull();
    expect(placeCard(null, card, viewport)).toEqual({ left: 25, top: 322 });
    const target = visibleTarget({ left: 350, top: 10, bottom: 40, right: 410 }, viewport);
    expect(placeCard(target, card, viewport)).toEqual({ left: 38, top: 56 });
    expect(placeCard({ left: 0, top: 800, bottom: 840, right: 50 }, card, viewport)).toEqual({ left: 12, top: 588 });
    const desk = { width: 1440, height: 900 };
    expect(placeCard({ left: 0, top: 42, bottom: 864, right: 68 }, card, desk).left).toBe(80);
    expect(placeCard({ left: 1080, top: 42, bottom: 864, right: 1440 }, card, desk).left).toBe(728);
  });

  it("宽屏工作区移除固定宽度上限，按可用空间排布连板梯队", () => {
    for (const name of ["echelon/EchelonWorkspace", "deduction/ReviewOverviewFlow", "us/PersonalUsLedger"]) {
      expect(source(name)).not.toMatch(/max-w-\[(?:1680|1660)px\]/);
    }
    expect(source("echelon/EchelonWorkspace")).toContain("repeat(auto-fill,minmax(255px,1fr))");
    expect(source("echelon/LadderFunnelMap")).toContain("repeat(auto-fill,minmax(235px,1fr))");
  });
});
