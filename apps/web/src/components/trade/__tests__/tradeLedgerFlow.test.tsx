import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ReadingPosition } from "@/stores/readingPosition";
import { TradeWorkspace } from "../TradeWorkspace";
import type { Journal, Plan } from "../journal";

const route = vi.hoisted(() => ({ search: "", mobile: false }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({}),
  usePathname: () => "/trade",
  useSearchParams: () => new URLSearchParams(route.search),
}));
vi.mock("@/hooks/useNarrowScreen", () => ({
  useMobileWorkspace: () => route.mobile, useNarrowScreen: () => route.mobile, useSmallWorkspace: () => route.mobile,
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));

const plan: Plan = {
  id: "pool:one", symbol: "600410.SH", name: "样本甲", version: "v1", source: "情报研判·short_mainline",
  goal: "放量", status: "WATCHING", low: 12, high: 13, stop: 11, target: 14, saved_at: "2026-12-11",
};
const journal: Journal = {
  account: "actual", revision: 1, as_of: null, daily: {}, plans: [], fills: [],
  cost: 0, unrealized: 0, realized: 0, fees_missing: 0, positions: [],
};
let client: QueryClient;

beforeEach(() => {
  route.mobile = false;
  route.search = "";
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "trade", places: new ReadingPosition() });
  useAuthStore.getState().setAuth({ user_id: "1", role: "member", username: "test", display_name: "样本" }, "test");
});
afterEach(() => {
  client.clear();
  useAuthStore.getState().clearAuth();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function ledger(data: Journal = journal) {
  client.setQueryData(["trade-journal", "1", "actual", "main"], data);
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><TradeWorkspace /></QueryClientProvider>);
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
  spy.mockRestore();
  const tabs = html.split('aria-label="我的交易"')[1].split("</div>")[0];
  expect(tabs.match(/role="tab"/g)).toHaveLength(4);
  expect(tabs).toMatch(/持仓.*成交.*预案.*统计与复盘/);
  expect(html).not.toMatch(/short_mainline|WATCHING|NaN|Infinity|undefined|\[object Object\]/);
  const click = (label: string) => {
    const button = buttons.find(([, props, ...children]) =>
      children.includes(label) || (props as { title?: string })?.title === label);
    if (!button) throw new Error("未找到 " + label);
    (button[1] as { onClick: () => void }).onClick();
  };
  return { html, tabs, click };
}

describe("交易账本", () => {
  it.each([
    ["fills", "成交", "全部成交"], ["mistakes", "成交", "交易错题"], ["success", "成交", "成功案例"],
    ["review", "统计与复盘", "三分钟复盘"], ["insights", "统计与复盘", "三分钟复盘"],
    ["risk", "统计与复盘", "风险体检"], ["history", "统计与复盘", "历史档案"], ["reports", "统计与复盘", "周期报告"],
  ])("旧链接 tab=%s 定位至 %s 和 %s", (requested, main, filter) => {
    route.search = "tab=" + requested;
    const { html, tabs } = ledger();
    expect(tabs).toMatch(new RegExp('aria-selected="true"[^>]*><span>' + main));
    expect(html).toMatch(new RegExp('aria-pressed="true"[^>]*>' + filter));
  });

  it("只保留一个记账栏，收起时可从空态聚焦表单", () => {
    const first = ledger();
    expect(first.html.match(/<aside/g)).toHaveLength(1);
    expect(first.html).toContain("暂无持仓记录");
    expect(first.html).toContain("去选股建预案");
    expect(first.html).not.toMatch(/聚焦记一笔|开始记账|linearGradient|190 112|新建交易计划/);
    first.click("收起记一笔");
    const collapsed = ledger();
    expect(collapsed.html).toContain('data-composer-collapsed="true"');
    collapsed.click("聚焦记一笔");
    expect(ledger().html).toContain('data-composer-collapsed="false"');
  });

  it("选择预案自动展开，带入股票与版本，保留单独看图入口", () => {
    route.search = "tab=plans";
    const data = { ...journal, plans: [plan] };
    ledger(data).click("收起记一笔");
    const list = ledger(data);
    expect(list.html).toMatch(/新建预案.*样本甲.*看图.*记成交/);
    expect(list.tabs).toMatch(/预案.*>1<\/span>/);
    list.click("记成交");
    const result = ledger(data).html;
    expect(result).toContain('data-composer-collapsed="false"');
    expect(result).toContain("股票，已选样本甲");
    expect(result).toMatch(/关联交易预案<button[^>]*data-select-value="pool:one"/);
    expect(result).toContain("情报研判 · 短线主线 · 观察");
  });

  it("手机空态可以进出录入页", () => {
    route.mobile = true;
    ledger().click("聚焦记一笔");
    const editing = ledger();
    expect(editing.html).toContain('data-editing="true"');
    editing.click("返回");
    expect(ledger().html).toContain('data-editing="false"');
  });

  it("隐藏账本时不泄漏计数、股票和表单", () => {
    useTerminalStore.setState({ privacyMode: true });
    const { html, tabs } = ledger({ ...journal, plans: [plan] });
    expect(html).toContain("交易信息已隐藏");
    expect(html).not.toMatch(/样本甲|trade-composer/);
    expect(tabs).not.toContain(">1</span>");
  });
});
