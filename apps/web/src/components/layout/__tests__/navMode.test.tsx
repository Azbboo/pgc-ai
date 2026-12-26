import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AgentPage from "@/app/(terminal)/agent/page";
import { viewToPath } from "@/lib/routes";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { captureWorkspace, tabState } from "@/stores/workspaceTabs";
import { MobileBottomNav } from "../PrimaryNavRail";
import { ScreenerModeBar } from "@/components/screener/ScreenerModeBar";
import { TerminalShell } from "../TerminalShell";

const route = vi.hoisted(() => ({ path: "/", search: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({}),
  usePathname: () => route.path,
  useSearchParams: () => new URLSearchParams(route.search),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

const state = useTerminalStore.getState;
let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  client = new QueryClient();
  route.path = "/";
  route.search = "";
  useTerminalStore.setState(useTerminalStore.getInitialState());
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function shell() {
  route.path = viewToPath(state().activeView);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <TerminalShell><div /></TerminalShell>
    </QueryClientProvider>
  );
}

describe("单一时间轨导航与旧偏好平滑升级", () => {
  it("连板梯队直达，仅点亮当前入口", () => {
    useTerminalStore.setState({ activeView: "echelon" });
    const html = shell();
    expect(html).toMatch(/aria-current="page" aria-label="连板梯队"[^>]*href="\/echelon"/);
    expect(html).not.toMatch(/盘面切片.*连板梯队/);
  });

  it("仅渲染唯一时间轨与雷达页内工具，移除经典侧栏和模式切换", () => {
    const modes = (mode: "radar" | "auction" | "evolution") => renderToStaticMarkup(
      <ScreenerModeBar mode={mode} displayMode="split" historical={false} dayControl={<button>日期</button>}
        arena={null} loading={false} refreshing={false} poolCollapsed poolCount={2}
        setDisplayMode={vi.fn()} onTogglePool={vi.fn()} onRefresh={vi.fn()} />
    );
    expect(modes("radar")).toMatch(/日期.*图\+表.*象限图.*明细表.*刷新.*待买预案.*\(2\)/);
    expect(modes("radar")).not.toContain("选股工作台模式");
    expect(modes("auction")).toBe("");
    expect(modes("evolution")).toBe("");

    const html = shell();
    expect(html).toContain("交易日作战导航");
    expect(html).not.toMatch(/主视图导航栏|切换为经典侧栏|经典侧栏/);
  });

  it("移动端底栏统一为四幕时间轨，不再出现经典底栏", () => {
    useTerminalStore.setState({ marketMode: "CN_A", activeView: "watch" });
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}><MobileBottomNav /></QueryClientProvider>
    );
    expect(html.replace(/<[^>]*>/g, "")).toBe("竞价看盘策略复盘更多");
    expect(html).not.toContain("切换为经典侧栏");
  });

  it("投研专项页仅保留简洁返回条，不再渲染经典九项投研导航", () => {
    route.search = "mode=methods";
    const html = renderToStaticMarkup(<AgentPage />);
    expect(html).not.toContain("投研工作区");
    expect(html).toContain("返回 AI 精选");
    expect(html).toContain("个人投研库 · 个人方法");
  });

  it("隐私遮挡与回放模式正确隐藏速记与导航，且标签/登出不产生废弃导航键", () => {
    const snapshot = captureWorkspace(state());
    useAuthStore.getState().setAuth({ user_id: "1", role: "member", username: "test", display_name: "甲" }, "test");
    const { partialize } = useTerminalStore.persist.getOptions();
    const persisted = partialize?.(state()) as Record<string, unknown>;
    expect(persisted).not.toHaveProperty("navMode");
    expect(persisted).not.toHaveProperty("navRailExpanded");
    useTerminalStore.setState(tabState({ id: 2, pinned: false, snapshot }));
    performLocalLogout();
    expect("navMode" in state()).toBe(false);

    useTerminalStore.setState({ hideSymbols: true });
    expect(shell()).not.toMatch(/速记成交|replay\?focus/);
    useTerminalStore.setState({ hideSymbols: false, privacyMode: true });
    expect(shell()).not.toContain("速记成交");
    state().setActiveView("replay");
    expect(shell()).not.toMatch(/主视图导航栏|移动端主视图导航|看盘视图|工作标签/);
  });

  it("历史 localStorage 含 navMode=classic 时静默忽略废弃键并完整保留主题/字号/密度偏好", async () => {
    const legacy = {
      state: {
        navMode: "classic",
        navRailExpanded: true,
        opticTheme: "amber",
        fontLevel: "large",
        density: "compact",
        colorScheme: "green-up",
      },
      version: 0,
    };
    const persistOpts = useTerminalStore.persist.getOptions();
    const merged = persistOpts.merge?.(legacy.state, useTerminalStore.getInitialState()) as unknown as Record<string, unknown>;
    expect(merged).toMatchObject({
      opticTheme: "amber",
      fontLevel: "large",
      density: "compact",
      colorScheme: "green-up",
    });
    expect(merged).not.toHaveProperty("navMode");
    expect(merged).not.toHaveProperty("navRailExpanded");
  });
});
