import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import AgentPage from "@/app/(terminal)/agent/page";
import { viewToPath } from "@/lib/routes";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { captureWorkspace, tabState } from "@/stores/workspaceTabs";
import { MobileBottomNav, PrimaryNavRail } from "../PrimaryNavRail";
import { MarketSubnav } from "@/components/theme/MarketSubnav";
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
  // Read current client preferences in the server renderer instead of the initial hydration snapshot.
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

describe("本机导航模式", () => {
  it("连板梯队直达，仅点亮当前入口", () => {
    useTerminalStore.setState({ activeView: "echelon" });
    const html = shell();
    expect(html).toMatch(/aria-current="page" aria-label="连板梯队"[^>]*href="\/echelon"/);
    expect(html).not.toMatch(/盘面切片.*连板梯队/);
  });

  it("时间轨保留页内工具，经典模式恢复市场切换与选股模式", () => {
    const market = (enabled = true) => renderToStaticMarkup(
      <UsMarketAccessContext.Provider value={enabled}>
        <MarketSubnav><button>日期</button></MarketSubnav>
      </UsMarketAccessContext.Provider>
    );
    const modes = (mode: "radar" | "auction" | "evolution") => renderToStaticMarkup(
      <ScreenerModeBar mode={mode} displayMode="split" historical={false} dayControl={<button>日期</button>}
        arena={null} loading={false} refreshing={false} poolCollapsed poolCount={2} handleModeChange={vi.fn()}
        setDisplayMode={vi.fn()} onTogglePool={vi.fn()} onRefresh={vi.fn()} />
    );
    expect(renderToStaticMarkup(<MarketSubnav />)).toBe("");
    expect(market()).toContain("日期");
    expect(market()).not.toMatch(/切换市场研究视图|主线雷达/);
    expect(modes("radar")).toMatch(/日期.*图\+表.*象限图.*明细表.*刷新.*待买预案.*\(2\)/);
    expect(modes("radar")).not.toContain("选股工作台模式");
    expect(modes("auction")).toBe("");
    expect(modes("evolution")).toBe("");
    state().setNavMode("classic");
    expect(market(false)).not.toContain("跨市场");
    expect(market()).toMatch(/切换市场研究视图.*主线雷达.*涨停梯队.*产业全景.*跨市场.*日期/);
    for (const mode of ["radar", "auction", "evolution"] as const) {
      expect(modes(mode)).toMatch(/竞价选股.*选股雷达.*策略进化.*日期.*待买预案/);
    }
  });

  it("默认时间轨，切到经典侧栏后持久化，退出账号及恢复标签不覆盖偏好", () => {
    const snapshot = captureWorkspace(state());
    expect(state().navMode).toBe("flight");
    useAuthStore.getState().setAuth({ user_id: "1", role: "member", username: "test", display_name: "甲" }, "test");
    state().setNavMode("classic");
    const { partialize } = useTerminalStore.persist.getOptions();
    expect(partialize?.(state())).toMatchObject({ navMode: "classic" });
    useTerminalStore.setState(tabState({ id: 2, pinned: false, snapshot }));
    expect(state().navMode).toBe("classic");
    performLocalLogout();
    expect(state().navMode).toBe("classic");
    performLocalLogout();
    expect(state().navMode).toBe("classic");
    state().toggleNavMode();
    expect(state().navMode).toBe("flight");
    state().toggleNavMode();
    expect(state().navMode).toBe("classic");
  });

  it("默认不占用侧栏，经典模式替换时间轨并保留场景、速记和布局工具", () => {
    expect(renderToStaticMarkup(<QueryClientProvider client={client}><PrimaryNavRail /></QueryClientProvider>)).toBe("");
    const flight = shell();
    expect(flight).toContain("交易日作战导航");
    expect(flight).not.toMatch(/主视图导航栏|竞价矩阵/);
    state().setNavMode("classic");
    const classic = shell();
    expect(classic).not.toMatch(/交易日作战导航|更多工具箱/);
    expect(classic).toMatch(/今日总览.*实盘看盘.*竞价矩阵.*多股对比/);
    expect(classic).toMatch(/连板梯队.*产业全景.*强弱回放/);
    expect(classic).toMatch(/更多看盘工具/);
    expect(classic).toMatch(/布局.*速记成交.*新标签.*在新窗口打开当前页面/);
    state().toggleNavMode();
    expect(shell()).toContain("交易日作战导航");
  });

  it.each([
    ["CN_A", "watch", 8, "看盘市场交易精选更多"],
    ["US", "us_options", 5, "期权异动沙盘正股更多"],
  ] as const)("经典 %s 侧栏只显示本市场的页面和移动入口", (marketMode, activeView, count, mobile) => {
    client.setQueryData(["public-config"], { us_market_enabled: true });
    useTerminalStore.setState({ navMode: "classic", marketMode, activeView });
    const rail = renderToStaticMarkup(<QueryClientProvider client={client}><PrimaryNavRail /></QueryClientProvider>);
    expect(rail.includes('href="/plan"')).toBe(marketMode === "CN_A");
    expect(rail.match(/<a /g)).toHaveLength(count);
    expect(rail.match(/aria-current="page"/g)).toHaveLength(1);
    expect(rail).toContain("w-[64px]");
    expect(rail).toContain("切换为时间轨导航");
    state().toggleNavRail();
    expect(renderToStaticMarkup(<QueryClientProvider client={client}><PrimaryNavRail /></QueryClientProvider>)).toContain("w-[168px]");
    expect(renderToStaticMarkup(<QueryClientProvider client={client}><MobileBottomNav /></QueryClientProvider>).replace(/<[^>]*>/g, "")).toBe(mobile);
    if (marketMode === "US") expect(shell()).not.toMatch(/速记成交|竞价矩阵|交易日作战导航/);
  });

  it("仅经典投研页展示九个原有入口，切换后保留个人页面", () => {
    route.search = "mode=methods";
    state().setNavMode("classic");
    const classic = renderToStaticMarkup(<AgentPage />);
    expect(classic).toContain('aria-label="投研工作区"');
    expect(classic.match(/<a /g)).toHaveLength(9);
    expect(classic).toMatch(/返回 AI 精选.*研究任务.*个股研究.*个人档案.*跟踪任务.*资料库.*个人方法.*记忆与纪律.*圈内分享/);
    expect(classic).toMatch(/aria-current="page"[^>]*>个人方法/);
    expect(classic).toContain("返回 AI 精选");
    state().toggleNavMode();
    const flight = renderToStaticMarkup(<AgentPage />);
    expect(flight).not.toContain("投研工作区");
    expect(flight).toContain("返回 AI 精选");
  });

  it("经典模式下，隐藏股票不显示标签操作或带股票的回放地址，回放不显示导航", () => {
    useTerminalStore.setState({ navMode: "classic", hideSymbols: true });
    expect(shell()).not.toMatch(/新标签|速记成交|replay\?focus/);
    useTerminalStore.setState({ hideSymbols: false, privacyMode: true });
    expect(shell()).not.toContain("速记成交");
    state().setActiveView("replay");
    expect(shell()).not.toMatch(/主视图导航栏|移动端主视图导航|看盘视图|工作标签/);
  });
});
