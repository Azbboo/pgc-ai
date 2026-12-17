import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React, { useEffect, useState, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiBarrageFeedResponse, ApiBarrageMessageItem } from "@pgc-ai/api-contract";
import { BarrageSettings, OpsBarrageCard } from "@/components/admin/OpsBarrageCard";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { barrageApi } from "@/lib/barrageApi";
import { openBarrageSymbol } from "@/lib/barrageNavigation";
import { BARRAGE_PREFS_KEY, useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore, performLocalLogout } from "@/stores/useTerminalStore";
import { BarrageComposer, MessageInput } from "../BarrageComposer";
import { BarrageDrawer, HotSymbols, SourceControls } from "../BarrageDrawer";
import { BarrageMessage, Moderation } from "../BarrageMessage";
import { ReactButton, StockChip } from "../BarrageParts";
import { BarrageStage } from "../BarrageStage";
import { BarrageTopButton } from "../BarrageTopButton";

vi.mock("react", async (original) => {
  const react = await original<typeof import("react")>();
  return { ...react, useEffect: vi.fn(), useState: vi.fn(react.useState) };
});
vi.mock("@/components/shared/ControlledDialog", () => ({
  Root: ({ children }: { children: ReactNode }) => children,
  Portal: ({ children }: { children: ReactNode }) => children,
  Content: "aside", Overlay: "div", Title: "h2",
}));

const state = useBarrageStore.getState;
const desk = useTerminalStore.getState;
const user = { user_id: "u1", role: "admin", display_name: "盘手", username: "desk" };
const stock = { symbol: "600123.SH", name: "江南", market: "CN_A" as const, pct_chg: -1.23 };
const item: ApiBarrageMessageItem = {
  message_id: "m1", author_label: "老陈", channel: "CN_A", symbol: stock.symbol,
  symbol_market: stock.market, symbol_name: stock.name, mentions: [stock],
  stance: "BULL", like_count: 3, liked_by_me: false, is_anonymous: true, is_self: true,
  content: "<img src=x>看看量能", created_at: "2026-12-16T03:12:00Z",
};
const feed: ApiBarrageFeedResponse = {
  channel: "CN_A", enabled: true, online_count: 16, muted_until: null, mute_reason: "",
  hot_symbols: Array.from({ length: 6 }, (_, i) => ({
    ...stock, symbol: "60012" + (3 + i) + ".SH", name: stock.name + i,
    mention_count: 19 - i, bull_count: 3, bear_count: 2, relay_count: 4,
  })),
  items: [item],
};
const login = () => useAuthStore.getState().setAuth(user, "unit");
const signal: ApiBarrageMessageItem = {
  ...item, message_id: "sig", author_label: "首板精选", stance: "SIGNAL", content: "盘中首次触发",
  is_anonymous: false, is_self: false, like_count: 0,
};

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.stubGlobal("window", { matchMedia: () => ({ matches: false }) });
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useBarrageStore.setState(useBarrageStore.getInitialState());
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "watch", activeSymbol: "600001.SH" });
});
afterEach(() => {
  performLocalLogout();
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

type Control = {
  children?: ReactNode;
  role?: string;
  type?: string;
  disabled?: boolean;
  "aria-label"?: string;
  onClick?: () => unknown;
  onChange?: (value: unknown) => void;
  onKeyDown?: (event: unknown) => void;
};
type Element = ReactElement<Control>;
function nodes(root: ReactNode): Element[] {
  return React.Children.toArray(root).flatMap((child): Element[] =>
    React.isValidElement<Control>(child) ? [child, ...nodes(child.props.children)] : []);
}
function control(tree: Element, label: string) {
  return nodes(tree).find(({ props }) => props["aria-label"] === label ||
    React.Children.toArray(props.children).includes(label))!.props;
}

// Drive actual handlers on successive React server render passes, without a browser dependency.
function steps(component: () => Element, ...actions: Array<(tree: Element) => void>) {
  function Probe() {
    const tree = component();
    actions.shift()?.(tree);
    return tree;
  }
  return render(<UsMarketAccessContext.Provider value={true}><Probe /></UsMarketAccessContext.Provider>);
}

describe("偏好与账户隔离", () => {
  it("只写入五项偏好，推送、筛选和登出不会泄露或保留会话", async () => {
    const storage = new Map();
    const save = vi.fn((key, value) => storage.set(key, value));
    vi.stubGlobal("localStorage", { setItem: save, getItem: (key: string) => storage.get(key) });
    login();
    const prefs = { mode: "overlay", lanes: 3, opacity: 0.6, channelScope: "US", showStrategySignals: false } as const;
    state().setPreferences(prefs);
    state().hydrateFeed({ ...feed, mute_reason: "禁言" });
    state().openDrawer();
    state().setSymbolFilter(stock);
    state().setSourceFilter("TRADER");
    state().setConfig({ strategySignalsEnabled: false });
    useBarrageStore.setState({ connected: true });
    state().pushIncoming({ ...item, message_id: "m2" });
    expect(state().floatingQueue).toHaveLength(1);
    performLocalLogout();
    expect(JSON.parse(storage.get(BARRAGE_PREFS_KEY))).toEqual(prefs);
    expect(save.mock.calls.filter(([key]) => key === BARRAGE_PREFS_KEY)).toHaveLength(1);
    expect(state()).toMatchObject({ ...prefs, connected: false, enabled: true, drawerOpen: false,
      sourceFilter: "ALL", strategySignalsEnabled: true,
      onlineCount: 0, mutedUntil: null, muteReason: "", symbolFilter: null, hotSymbols: [], items: [], floatingQueue: [] });
    vi.resetModules();
    const restored = await import("@/stores/useBarrageStore");
    expect(restored.useBarrageStore.getState()).toMatchObject(prefs);
  });
  it("合并发送回执和推送，远端计数不覆盖本人共鸣，撤回同步移除，飘屏封顶", () => {
    state().pushIncoming(item);
    state().pushIncoming(item);
    expect(state().items).toHaveLength(1);
    expect(state().floatingQueue).toHaveLength(1);
    state().applyReaction({ message_id: "m1", like_count: 4, liked_by_me: true });
    state().applyReaction({ message_id: "m1", like_count: 6 });
    expect(state().items[0]).toMatchObject({ like_count: 6, liked_by_me: true });
    expect(state().floatingQueue[0].item).toEqual(state().items[0]);
    state().removeMessage("m1");
    expect([state().items, state().floatingQueue]).toEqual([[], []]);
    for (let i = 0; i < 65; i++) state().pushIncoming({ ...item, message_id: String(i) });
    expect(state().floatingQueue).toHaveLength(16);
    expect(state().items).toHaveLength(50);
    expect(state().items[0].message_id).toBe("64");
    state().setPreferences({ lanes: 12 });
    for (let i = 0; i < 55; i++) state().pushIncoming({ ...item, message_id: "full-" + i });
    expect(state().floatingQueue).toHaveLength(48);
    expect(new Set(state().floatingQueue.map((entry) => entry.lane)).size).toBe(12);
    expect(state().floatingQueue.some((entry) => entry.delayMs >= 3200)).toBe(true);
    state().setEnabled(false);
    expect(state().floatingQueue).toEqual([]);
  });
});

describe("飘屏层与导航", () => {
  it("小屏按实际可见轨道调度并发策略，第三条等待前一条让出位置", () => {
    vi.stubGlobal("window", { matchMedia: (query: string) => ({ matches: query.includes("max-width") }) });
    state().setPreferences({ lanes: 3 });
    state().pushIncoming(signal);
    state().pushIncoming({ ...signal, message_id: "res", is_resonance: true });
    state().pushIncoming({ ...signal, message_id: "another" });
    const [first, second, third] = state().floatingQueue;
    expect([first.lane, second.lane]).toEqual([0, 1]);
    expect(third.delayMs).toBeGreaterThan(6000);
    const html = render(<BarrageStage />);
    expect(html).toContain("top:40px");
    expect(html).not.toContain("top:80px");
  });
  it("单策略和共振胶囊有独立标识，零赞共振也有金边，均可选股和共鸣", async () => {
    login();
    state().pushIncoming(signal);
    const single = render(<BarrageStage />);
    expect(single).toContain("border-optic/55");
    expect(single).toContain('title="策略出股信号"');
    expect(single).toContain("lucide-zap");
    expect(single).toContain(">策略<");
    expect(single).not.toContain("border-gold/70");
    const resonance = { ...signal, message_id: "res", is_resonance: true };
    state().pushIncoming(resonance);
    const both = render(<BarrageStage />);
    expect(both).toContain("border-gold/70");
    expect(both).toContain('title="多策略共振出股"');
    expect(both).toContain(">共振<");
    expect(both.match(/共鸣 \+1/g)).toHaveLength(2);
    expect(both.match(/江南/g)).toHaveLength(2);
    const card = render(<BarrageMessage item={resonance} />);
    expect(card).toContain("border-l-2 border-l-gold");
    expect(card).toContain(">撤回<");
    expect(card).not.toContain("禁言");
    steps(() => StockChip({ stock: signal.mentions[0] }), (tree) => tree.props.onClick?.());
    expect(desk().activeSymbol).toBe(signal.symbol);
    vi.spyOn(barrageApi, "react").mockResolvedValue({ message_id: "sig", liked_by_me: true, like_count: 1 });
    steps(() => ReactButton({ item: signal }), (tree) => tree.props.onClick?.());
    await vi.waitFor(() => expect(state().floatingQueue[0].item.liked_by_me).toBe(true));
  });
  it("仅胶囊可点击，悬停与聚焦暂停，正文转义，高共识金边，点击切主图", () => {
    const css = readFileSync(resolve(__dirname, "../Barrage.module.css"), "utf8");
    expect(css).toMatch(/\.stage\s*\{[^}]*pointer-events: none/);
    expect(css).toMatch(/\.stage\s*\{[^}]*z-index:\s*42/);
    expect(css).toMatch(/\.capsule\s*\{[^}]*pointer-events: auto/);
    expect(css).toMatch(/:hover, .capsule:focus-within\s*\{\s*animation-play-state: paused/);
    expect(css).toContain("prefers-reduced-motion: reduce");
    state().pushIncoming(item);
    const html = render(<BarrageStage />);
    expect(html).toContain("border-gold/70");
    expect(html).toContain("&lt;img src=x&gt;");
    expect(html).toContain("-1.23%");
    expect(html).toContain("看多");
    expect(html).toContain("<svg");
    steps(() => StockChip({ stock }), (tree) => tree.props.onClick?.());
    expect(desk().activeSymbol).toBe(stock.symbol);
  });
  it("隐私遮挡、回放、关闭、仅抽屉和全站暂停均不展示", () => {
    state().pushIncoming(item);
    for (const key of ["privacyMode", "hideResearch", "hideSymbols"]) {
      useTerminalStore.setState({ [key]: true });
      expect(render(<BarrageStage />)).toBe("");
      useTerminalStore.setState({ [key]: false });
    }
    useTerminalStore.setState({ activeView: "replay" });
    expect(render(<BarrageStage />)).toBe("");
    useTerminalStore.setState({ activeView: "watch" });
    for (const mode of ["off", "drawer"] as const) {
      useBarrageStore.setState({ mode });
      expect(render(<BarrageStage />)).toBe("");
    }
    useBarrageStore.setState({ mode: "overlay", enabled: false });
    expect(render(<BarrageStage />)).toBe("");
  });
  it("选股页保持原路由，美股跨市场进入期权，其他美股页打开快览", () => {
    useTerminalStore.setState({ activeView: "screener" });
    const us = { market: "US", symbol: "AMD", name: "超威" } as const;
    openBarrageSymbol(stock, { canAccessUsMarket: false, routeView: "screener", marketMode: "CN_A" });
    expect(desk()).toMatchObject({ activeView: "screener", quickViewSymbol: stock.symbol });
    openBarrageSymbol(us, { canAccessUsMarket: true, routeView: "screener", marketMode: "CN_A" });
    expect(desk()).toMatchObject({ activeView: "us_options", marketMode: "US", usSelectedSymbol: "AMD" });
    useTerminalStore.setState({ activeView: "us_flow" });
    openBarrageSymbol(us, { canAccessUsMarket: true, routeView: "us_flow", marketMode: "US" });
    expect(desk().quickViewSymbol).toBe("AMD");
  });
  it("游客点共鸣打开登录，登录后更新本人选择", async () => {
    const react = vi.spyOn(barrageApi, "react").mockResolvedValue({ message_id: "m1", liked_by_me: true, like_count: 4 });
    state().pushIncoming(item);
    steps(() => ReactButton({ item }), (tree) => tree.props.onClick?.());
    expect(desk().guestAuthGate).toBeTruthy();
    expect(react).not.toHaveBeenCalled();
    login();
    steps(() => ReactButton({ item }), (tree) => tree.props.onClick?.());
    await vi.waitFor(() => expect(state().items[0].liked_by_me).toBe(true));
  });
});

describe("交易大厅", () => {
  it("关掉策略出股立即清除策略飘屏，仍可单独查看历史，交易员筛选不影响飘屏", () => {
    const save = vi.fn();
    vi.stubGlobal("localStorage", { setItem: save });
    const drawer = () => render(<BarrageDrawer />);
    const click = (name: string) => steps(SourceControls, (tree) => control(tree, name).onClick?.());
    state().pushIncoming(signal);
    state().pushIncoming(item);
    expect(drawer()).toContain("盘中首次触发");
    click("策略出股飘屏开关");
    expect(save).toHaveBeenCalledWith(BARRAGE_PREFS_KEY, expect.stringContaining('"showStrategySignals":false'));
    expect(state().floatingQueue.map((entry) => entry.item)).toEqual([item]);
    expect(drawer()).not.toContain("盘中首次触发");
    click("策略信号");
    state().pushIncoming({ ...item, message_id: "new" });
    expect(state().items).toEqual([signal]);
    expect(state().floatingQueue).toHaveLength(2);
    expect(drawer()).toContain("盘中首次触发");
    expect(drawer()).not.toContain("看看量能");
    state().setConfig({ strategySignalsEnabled: false });
    expect(drawer()).toContain("后台已暂停盘中策略自动播报");
    click("交易员");
    expect(drawer()).toContain("暂无交易员弹幕");
    click("策略出股飘屏开关");
    state().pushIncoming({ ...signal, message_id: "paused" });
    expect(state().floatingQueue).toHaveLength(2);
    state().setConfig({ strategySignalsEnabled: true });
    state().pushIncoming({ ...signal, message_id: "visible" });
    expect(state().items).toEqual([]);
    expect(state().floatingQueue).toHaveLength(3);
    state().setConfig({ strategySignalsEnabled: false });
    expect(state().floatingQueue).toHaveLength(2);
    click("策略信号");
    expect(drawer()).toContain("暂无策略信号弹幕");
    click("全部");
    expect(drawer()).toContain("暂无相关弹幕");
    expect(save).toHaveBeenCalledTimes(2);
  });
  it("顶栏人数、近半小时只取前五、按股筛选与清除、管理员权限", () => {
    state().hydrateFeed(feed);
    useBarrageStore.setState({ connected: true, drawerOpen: true });
    expect(render(<BarrageTopButton />)).toContain("16");
    const html = render(<BarrageDrawer />);
    expect(html).toContain("交易大厅弹幕");
    expect(html).toContain("江南4");
    expect(html).not.toContain("江南5");
    expect(html).not.toContain(">撤回<");
    steps(HotSymbols, (tree) => control(tree, "仅看江南1").onClick?.());
    const filtered = render(<BarrageDrawer />);
    expect(filtered).toContain("仅看 江南1 相关弹幕");
    expect(filtered).not.toContain("看看量能");
    steps(HotSymbols, (tree) => control(tree, "清除").onClick?.());
    expect(state().symbolFilter).toBeNull();
    login();
    expect(render(<BarrageMessage item={item} />)).toContain(">撤回<");
  });
  it("当前股、立场、匿名与字数限制，中文输入确认键不会发出，发送回声不重复飘屏", async () => {
    login();
    const send = vi.spyOn(barrageApi, "postMessage").mockResolvedValue(item);
    const html = steps(MessageInput,
      (tree) => control(tree, "附带当前股").onClick?.(),
      (tree) => control(tree, "打板").onClick?.(),
      (tree) => nodes(tree).find((n) => n.props.type === "checkbox")!.props.onChange?.({ target: { checked: true } }),
      (tree) => control(tree, "弹幕内容").onChange?.({ target: { value: "量".repeat(61) } }),
      (tree) => {
        const press = (isComposing: boolean) => control(tree, "弹幕内容").onKeyDown?.({
          nativeEvent: { isComposing }, key: "Enter", preventDefault: vi.fn(),
        });
        press(true);
        expect(send).not.toHaveBeenCalled();
        press(false);
      });
    for (const label of ["闲聊", "看多", "打板", "看空", "60/60", "600001.SH"]) expect(html).toContain(label);
    expect(html).not.toMatch(/策略|共振|SIGNAL/);
    expect(send).toHaveBeenCalledWith({ content: "量".repeat(60), symbol: "600001.SH",
      channel: "CN_A", stance: "RELAY", is_anonymous: true });
    await Promise.resolve();
    expect(state().floatingQueue.map((entry) => entry.item)).toEqual([item]);
    state().finishFlight(item.message_id);
    state().pushIncoming(item);
    expect(state().items).toEqual([item]);
    expect(state().floatingQueue).toEqual([]);
    expect(state().floatedIds).toEqual([item.message_id]);
  });
  it("美元符号联想、上下键确认挂载美股并保留前文", () => {
    useTerminalStore.setState({ usUniverse: [{ symbol: "AAPL", name_cn: "苹果" }, { symbol: "AMD", name_cn: "超威" }] });
    const html = steps(MessageInput,
      (tree) => control(tree, "弹幕内容").onChange?.({ target: { value: "观察$A" } }),
      ...["ArrowDown", "Enter"].map((key) => (tree: Element) =>
        control(tree, "弹幕内容").onKeyDown?.({ nativeEvent: {}, key, preventDefault: vi.fn() })));
    expect(html).toContain("取消附带超威");
    expect(html).toContain('value="观察"');
  });
  it("游客、永久和限时禁言、暂停均没有输入框", () => {
    const html = () => render(<BarrageComposer />);
    expect(html()).toContain("登录参与互动");
    login();
    useBarrageStore.setState({ muteReason: "刷屏" });
    expect(html()).toContain("永久禁言");
    expect(html()).toContain("刷屏");
    useBarrageStore.setState({ mutedUntil: "2030-03-03T12:00:00Z" });
    expect(html()).toContain("禁言至");
    state().setEnabled(false);
    expect(html()).toContain("全站弹幕当前已暂停");
    expect(html()).not.toContain("<input");
  });
  it("管理员内联设置禁言时长和原因，通过消息编号禁言与撤回", async () => {
    login();
    state().hydrateFeed(feed);
    const mute = vi.spyOn(barrageApi, "mute").mockResolvedValue(muted);
    const remove = vi.spyOn(barrageApi, "deleteMessage").mockResolvedValue({ ok: true });
    const row = () => Moderation({ id: "m1" });
    const html = steps(row, (tree) => control(tree, "禁言").onClick?.(),
      (tree) => control(tree, "禁言时长").onChange?.("10m"),
      (tree) => control(tree, "禁言原因").onChange?.({ target: { value: "刷屏" } }),
      (tree) => control(tree, "确认禁言").onClick?.());
    expect(html).toContain('data-select-value="10m"');
    expect(mute).toHaveBeenCalledWith({ message_id: "m1", duration: "10m", reason: "刷屏" });
    steps(row, (tree) => control(tree, "撤回").onClick?.());
    expect(remove).toHaveBeenCalledWith("m1");
    await vi.waitFor(() => expect(state().items).toEqual([]));
  });
});

const muted = { user_id: "u2", username: "sky", display_name: "阿天", muted_until: null,
  reason: "刷屏", muted_by: "u1", created_at: item.created_at };
const switches = { enabled: true, strategy_signals_enabled: true };
function loaded(settings = switches, busy = false, error = false, testing = false, save = vi.fn()) {
  vi.mocked(useState).mockReturnValueOnce([settings, save]);
  for (const value of [[muted], busy, error, testing]) vi.mocked(useState).mockReturnValueOnce([value, vi.fn()]);
  return BarrageSettings();
}

it.each([
  ["全站弹幕总开关", "enabled", "strategy_signals_enabled"],
  ["策略出股弹幕总开关", "strategy_signals_enabled", "enabled"],
] as const)("%s 的迟到回执不覆盖另一个开关的并发更新", async (label, key, sibling) => {
  login();
  const reply = Promise.withResolvers<typeof switches>();
  const put = vi.spyOn(barrageApi, "setSettings").mockReturnValueOnce(reply.promise);
  const save = vi.fn();
  steps(() => loaded(switches, false, false, false, save), (tree) => control(tree, label).onClick?.());
  expect(put).toHaveBeenCalledWith({ [key]: false });
  state().setConfig(sibling === "enabled" ? { enabled: false } : { strategySignalsEnabled: false });
  reply.resolve({ ...switches, [key]: false });
  await reply.promise;
  expect(state()).toMatchObject({ enabled: false, strategySignalsEnabled: false });
  const merge = save.mock.calls[0][0];
  expect(merge({ ...switches, [sibling]: false })).toEqual({ enabled: false, strategy_signals_enabled: false });
});

it("管理端读取总开关与名单，切换及解禁调用正确账号", async () => {
  login();
  const get = vi.spyOn(barrageApi, "getSettings").mockResolvedValue(switches);
  const list = vi.spyOn(barrageApi, "getMutes").mockResolvedValue([muted]);
  const toggle = vi.spyOn(barrageApi, "setSettings").mockResolvedValue({ ...switches, enabled: false });
  const release = vi.spyOn(barrageApi, "unmute").mockResolvedValue({ ok: true });
  render(<OpsBarrageCard />);
  const dispose = vi.mocked(useEffect).mock.calls.at(-1)?.[0]();
  expect(get).toHaveBeenCalled();
  expect(list).toHaveBeenCalled();
  await Promise.resolve();
  dispose?.();
  const html = steps(loaded, (tree) => control(tree, "全站弹幕总开关").onClick?.());
  expect(html).toContain("永久禁言");
  expect(html).toContain("sky");
  expect(toggle).toHaveBeenCalledWith({ enabled: false });
  steps(loaded, (tree) => control(tree, "解禁").onClick?.());
  expect(release).toHaveBeenCalledWith("u2");
});

const preview = "试播一条最新实盘出股";
it("只提交策略开关，立即同步飘屏，任一开关暂停或处理中都不能试播", async () => {
  login();
  state().pushIncoming(signal);
  const paused = { ...switches, strategy_signals_enabled: false };
  const fetch = vi.fn().mockResolvedValue(Response.json(paused));
  vi.stubGlobal("fetch", fetch);
  steps(loaded, (tree) => control(tree, "策略出股弹幕总开关").onClick?.());
  expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/\/barrage\/settings$/),
    expect.objectContaining({ method: "PUT", body: JSON.stringify({ strategy_signals_enabled: false }) }));
  await vi.waitFor(() => expect(state()).toMatchObject({ enabled: true, strategySignalsEnabled: false, floatingQueue: [] }));
  expect(desk().toasts.at(-1)?.title).toBe("策略出股弹幕已暂停");
  for (const setup of [() => loaded(paused), () => loaded({ ...switches, enabled: false }),
    () => loaded(switches, true), () => loaded(switches, false, true), () => loaded(switches, false, false, true)]) {
    steps(setup, (tree) => expect(control(tree, preview).disabled).toBe(true));
  }
});

it.each([
  [200, "已试播实盘出股：江南"], [404, "暂无可用实盘策略出股样本"],
  [429, "操作过于频繁，请 5 秒后再试"], [403, "策略出股弹幕当前已暂停，请先开启后再试播"],
] as const)("试播空请求并显示结果 %s", async (status, title) => {
  login();
  const fetch = vi.fn().mockResolvedValue(Response.json(status === 200 ? signal : { detail: title }, { status }));
  vi.stubGlobal("fetch", fetch);
  steps(loaded, (tree) => control(tree, preview).onClick?.());
  expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/\/barrage\/admin\/test-signal$/),
    expect.objectContaining({ method: "POST" }));
  expect(fetch.mock.calls[0][1].body).toBeUndefined();
  await vi.waitFor(() => expect(desk().toasts.at(-1)).toMatchObject({ title, tone: status === 200 ? "success" : "warn" }));
});

it("D 是双向开关，输入、隐私和其他弹层排除，退出键优先收起弹幕", () => {
  const keyboard = new EventTarget();
  vi.stubGlobal("window", keyboard);
  vi.stubGlobal("document", { querySelector: () => null });
  function Keyboard() { useGlobalShortcuts(); return null; }
  const client = new QueryClient();
  render(<QueryClientProvider client={client}><Keyboard /></QueryClientProvider>);
  const dispose = vi.mocked(useEffect).mock.calls.at(-1)?.[0]();
  function key(key: string, tagName = "BODY") {
    const event = Object.assign(new Event("keydown", { cancelable: true }), { key });
    Object.defineProperty(event, "target", { value: { tagName, closest: () => null } });
    keyboard.dispatchEvent(event);
    return event.defaultPrevented;
  }
  expect(key("D", "INPUT")).toBe(false);
  useTerminalStore.setState({ privacyMode: true });
  expect(key("d")).toBe(false);
  useTerminalStore.setState({ privacyMode: false, settingsModalOpen: true });
  expect(key("d")).toBe(false);
  useTerminalStore.setState({ settingsModalOpen: false });
  expect(key("D")).toBe(true);
  expect(state().drawerOpen).toBe(true);
  key("d");
  expect(state().drawerOpen).toBe(false);
  key("d");
  useTerminalStore.setState({ quickFillOpen: true });
  expect(key("Escape")).toBe(true);
  expect(desk().quickFillOpen).toBe(true);
  expect(state().drawerOpen).toBe(false);
  dispose?.();
  client.clear();
});
