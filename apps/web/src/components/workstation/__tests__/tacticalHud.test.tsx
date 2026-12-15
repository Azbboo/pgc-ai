import React, { useEffect } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Journal, Plan } from "@/components/trade/journal";
import { useGlobalShortcuts } from "@/hooks/useGlobalShortcuts";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { ResearchPoolItem } from "@/types/screener";
import { getThemeColors } from "@/lib/themeColors";
import { api } from "@/lib/api";
import { TacticalSizingPopover } from "../TacticalSizingPopover";
import { useTacticalAlerts } from "../useTacticalAlerts";
import { paintChartOverlay } from "../chartOverlay";
import { TacticalBandsOverlay } from "../TacticalBandsOverlay";
import { TacticalCaliperHud, TacticalQfqHint } from "../TacticalCaliperHud";
import { computeTacticalMetrics, type TacticalSpec } from "../tacticalModel";
import { dismissTactical, tacticalRecords, useTacticalChart } from "../useTacticalChart";

// Capture the DOM listener effect without adding a DOM dependency to the Node test runner.
vi.mock("react", async (original) => ({
  ...(await original<typeof import("react")>()),
  useEffect: vi.fn(),
}));

const symbol = "600410.SH";
const owner = "tactical-test";
const state = useTerminalStore.getState;
const levels = { low: 99, high: 101, target: 113.4, stop: 95 };
const draft: TacticalSpec = { source: "draft", sourceLabel: "落子推演", levels, livePrice: 100 };
const plan: Plan = {
  id: "book:a",
  version: "a",
  symbol,
  source: "个人",
  status: "在跟",
  goal: "测试",
  name: "测试",
  ...levels,
};
const pool = {
  symbol,
  ai_grade: "A",
  ai_summary: { price: 100 },
  strike_low: 90,
  strike_high: 91,
  stop_price: 88,
  target_price: 115,
} as ResearchPoolItem;
const journal: Journal = {
  account: "actual",
  revision: 1,
  as_of: null,
  daily: {},
  fills: [],
  plans: [],
  cost: 9419,
  unrealized: null,
  realized: 0,
  fees_missing: 0,
  positions: [
    {
      symbol,
      name: "测试",
      quantity: 100,
      average: 94.19,
      cost: 9419,
      close: null,
      valuation: null,
      unrealized: null,
    },
  ],
};
let client: QueryClient;
function signIn() {
  useAuthStore
    .getState()
    .setAuth({ user_id: owner, role: "member", username: owner, display_name: "测试" }, "test");
}

beforeEach(() => {
  client = new QueryClient();
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeSymbol: symbol,
    activeView: "watch",
  });
});
afterEach(() => {
  client.clear();
  performLocalLogout();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderHud(spec: TacticalSpec) {
  return renderToStaticMarkup(
    <TacticalCaliperHud
      spec={spec}
      metrics={computeTacticalMetrics(spec)}
      onDismiss={vi.fn()}
      onSave={vi.fn()}
      onReset={vi.fn()}
      onQuickFill={vi.fn()}
      onSetAlerts={vi.fn()}
      alertBusy={false}
      alertDone={null}
    />,
  );
}

describe("战术推演交接", () => {
  const seed = { symbol: " 600410.sh ", sourceLabel: "参谋点位", ...levels };
  it("从其他页面恢复单图并一次写入沙盘，不持久化，同股连续点击也能替换", () => {
    useTerminalStore.setState({
      activeView: "agent", chartLayoutMode: "quad", watchPanel: "overview", klinePeriod: "week",
      chartAlertVersion: "old", tacticalMutedSymbol: symbol, pickMode: "stop", customPoolId: "old",
    });
    const changes = vi.fn();
    const dispose = useTerminalStore.subscribe(changes);
    state().openTacticalSeed(seed);
    dispose();
    expect(changes).toHaveBeenCalledOnce();
    expect(state()).toMatchObject({
      activeSymbol: symbol, activeView: "watch", marketMode: "CN_A", watchPanel: "chart",
      chartLayoutMode: "single", klinePeriod: "day", klineAdjustMode: "none", tacticalMutedSymbol: null,
      pickMode: null, chartPlan: "draft", chartAlertVersion: null, customPricesSymbol: symbol,
      customTrigPrice: 101, customStopPrice: 95, customTargetPrice: 113.4, customPricesPinned: false,
      customPoolId: null, tacticalSeed: { ...seed, symbol },
    });
    expect(useTerminalStore.persist.getOptions().partialize?.(state())).not.toHaveProperty("tacticalSeed");
    const first = state().tacticalSeed?.id;
    state().openTacticalSeed({ ...seed, high: 102.345, sourceLabel: "副驾驶点位", navigate: false });
    expect(state().tacticalSeed?.id).not.toEqual(first);
    expect(state().tacticalSeed?.high).toBe(102.35);
    state().clearTacticalSeed();
    expect(state().tacticalSeed).toBeNull();
    expect(state().chartPlan).toBe("draft");
  });
  it("保护隐私、无效价位与跨股票边界", () => {
    for (const mask of ["hideSymbols", "privacyMode", "hideResearch"] as const) {
      useTerminalStore.setState({ [mask]: true });
      const before = state();
      state().openTacticalSeed(seed);
      expect(state()).toBe(before);
      useTerminalStore.setState({ [mask]: false });
    }
    for (const patch of [{ symbol: "" }, { stop: 98.999 }, { low: 102 }, { target: NaN }]) {
      const before = state();
      state().openTacticalSeed({ ...seed, ...patch });
      expect(state()).toBe(before);
    }
    state().openTacticalSeed(seed);
    dismissTactical();
    expect(state().tacticalSeed).toBeNull();
    state().openTacticalSeed(seed);
    state().selectStock("600519.SH", false);
    expect(state().tacticalSeed).toBeNull();
    state().openTacticalSeed(seed);
    performLocalLogout();
    expect(state().tacticalSeed).toBeNull();
  });
});

function hudActions() {
  let click!: () => void;
  function Probe() {
    const hud = TacticalCaliperHud({
      ...useTacticalAlerts(symbol, "样本"), spec: draft, metrics: computeTacticalMetrics(draft),
      onDismiss: vi.fn(), onSave: vi.fn(), onReset: vi.fn(), onQuickFill: vi.fn(),
    });
    const actions = hud.props.children.at(-1);
    click = actions.props.children[0].props.onClick;
    return hud;
  }
  renderToStaticMarkup(<Probe />);
  return click;
}

describe("仓位与双价提醒", () => {
  it("按入场上沿计算，调整预算同步沙盘，整手不足可继续调整", () => {
    expect(renderHud(draft)).toContain("建议 1,600股 · 32.3%");
    expect(renderHud({ ...draft, source: "pool" })).toContain("设提醒");
    expect(renderHud({ ...draft, levels: { ...levels, stop: 101 } })).not.toContain("设提醒");
    const lines = { trig: levels.high, stop: levels.stop, target: levels.target };
    const close = vi.fn();
    let change!: ((value: number) => void)[], expand!: () => void;
    function Probe() {
      const view = TacticalSizingPopover({ lines, close });
      change = view.props.children[0].props.children.map((label: React.ReactElement<{ children: React.ReactElement[] }>) =>
        (label.props.children[1].props as { onChange: (n: number) => void }).onChange);
      expand = view.props.children.at(-1).props.onClick;
      return view;
    }
    expect(renderToStaticMarkup(<Probe />)).toMatch(/建议股数.*1,600 股.*仓位占比.*约需资金.*达目标.*触防守.*限亏额/);
    change[0](20);
    change[1](1.5);
    expect(state()).toMatchObject({ sandboxCapitalWan: 20, sandboxRiskPct: 1.5 });
    expect(renderHud(draft)).toContain("建议 500股 · 25.3%");
    expand();
    expect(close).toHaveBeenCalledOnce();
    expect(state()).toMatchObject({ showRiskSandbox: true, customPricesPinned: true, customTrigPrice: 101, customStopPrice: 95 });
    state().setSandboxConfig({ capitalWan: 0.1 });
    expect(renderHud(draft)).toContain("不足100股");
    expect(renderToStaticMarkup(<Probe />)).toContain("按当前资金与限亏不足 100 股");
  });
  it("游客仅提示登录，会员防重复提交并更新提醒列表", async () => {
    const rules = [{ rule_id: "test" }] as ReturnType<typeof state>["monitorRules"];
    const save = vi.spyOn(api, "savePricePair").mockResolvedValue({ created: 2, rules, watchlist: null });
    hudActions()();
    expect(state().guestAuthGate?.reason).toBe("登录后可一键挂入场与防守双价提醒");
    expect(save).not.toHaveBeenCalled();
    signIn();
    const click = hudActions();
    click();
    click();
    await vi.waitFor(() => expect(state().monitorRules).toEqual(rules));
    expect(save).toHaveBeenCalledTimes(1);
    expect(save).toHaveBeenCalledWith("test", { symbol, name: "样本", source: "sandbox", entry: 101, stop: 95 });
    expect(state().toasts.at(-1)).toMatchObject({ title: "样本 · 已挂双价提醒", description: "入场 101.00 · 防守 95.00" });
  });
  it("提醒失败提示可重试，切换账号后不写入旧请求结果", async () => {
    signIn();
    const save = vi.spyOn(api, "savePricePair").mockRejectedValueOnce(new Error("offline"));
    hudActions()();
    await vi.waitFor(() => expect(state().toasts.at(-1)?.tone).toBe("danger"));
    save.mockResolvedValue({ created: 2, rules: [], watchlist: null });
    hudActions()();
    performLocalLogout();
    await Promise.resolve();
    expect(state().toasts.some((t) => t.tone === "success")).toBe(false);
  });
});

describe("图上战术卡尺", () => {
  it("战术带接管主图时不重复绘制盈亏沙盘，关闭后恢复原画布", () => {
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "monospace" }));
    const ctx = { setTransform: vi.fn(), clearRect: vi.fn() };
    const canvas = { getContext: () => ctx } as unknown as HTMLCanvasElement;
    const priceToCoordinate = vi.fn(() => null);
    const draw = (suppressCanvasRiskBand: boolean) =>
      paintChartOverlay(
        canvas,
        { priceToCoordinate } as unknown as Parameters<typeof paintChartOverlay>[1],
        { clientWidth: 600, clientHeight: 400 } as HTMLDivElement,
        {
          priceScale: () => ({ width: () => 60 }),
          timeScale: () => ({ height: () => 20 }),
        } as unknown as Parameters<typeof paintChartOverlay>[3],
        null,
        true,
        getThemeColors("midnight", "red-up"),
        {
          showRiskSandbox: true,
          suppressCanvasRiskBand,
          trigPrice: 100,
          stopPrice: 94,
          targetPrice: 115,
          showChip: false,
          chipBins: [],
        },
      );
    draw(true);
    expect(ctx.clearRect).toHaveBeenCalledOnce();
    expect(priceToCoordinate).not.toHaveBeenCalled();
    draw(false);
    expect(priceToCoordinate).toHaveBeenCalledTimes(3);
  });
  it("草稿显示实时盈亏比、三项读数和推演操作", () => {
    const html = renderHud(draft);
    for (const text of [
      "落子推演",
      "盈亏比 2.68:1",
      "在区间内",
      "空间 +13.4%",
      "风险 −5.0%",
      "保存为计划",
      "重置",
      "纯裸K",
    ])
      expect(html).toContain(text);
    expect(html).toContain('data-grade="high"');
    expect(html).not.toContain("速记");
  });
  it("已保存预案显示距离、速记和退出操作，缺少防守价时不冒充零风险", () => {
    const html = renderHud({
      ...draft,
      source: "plan",
      sourceLabel: "实盘预案",
      livePrice: 97.9,
      levels: { low: 99, high: 101 },
    });
    expect(html).toMatch(/实盘预案.*待补全.*距入场 −2.1%.*速记.*纯裸K/);
    expect(html).not.toMatch(/保存为计划|重置|NaN|Infinity|undefined/);
  });
  it("高带展示读数，成本仅在主图可见时出现", () => {
    function bands(cost: number) {
      return renderToStaticMarkup(
        <TacticalBandsOverlay
          levels={{ ...levels, cost }}
          metrics={computeTacticalMetrics(draft)}
          project={(p) => (120 - p) * 10}
          height={300}
        />,
      );
    }
    expect(bands(100)).toMatch(/目标 \+13.4%.*入场带.*风险 −5.0%.*持仓均价 100.00/);
    for (const cost of [0, 50, 130, Infinity]) expect(bands(cost)).not.toContain("持仓均价");
  });
  it("切不复权和关闭提示各执行一次独立操作", () => {
    const onSwitch = vi.fn(),
      onDismiss = vi.fn();
    const hint = TacticalQfqHint({ onSwitch, onDismiss });
    expect(renderToStaticMarkup(hint)).toContain("有战术预案 · 切不复权显图");
    const [change, close] = React.Children.toArray(hint.props.children) as React.ReactElement<{
      onClick: () => void;
      onDismiss: () => void;
    }>[];
    change.props.onClick();
    expect(onSwitch).toHaveBeenCalledOnce();
    expect(onDismiss).not.toHaveBeenCalled();
    close.props.onDismiss();
    expect(onDismiss).toHaveBeenCalledOnce();
  });
});

function layer(aligned: boolean, daily = true, hidden = false) {
  let view!: ReturnType<typeof useTacticalChart>;
  function Probe() {
    view = useTacticalChart(symbol, pool, daily, aligned, hidden);
    return null;
  }
  renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Probe />
    </QueryClientProvider>,
  );
  return view;
}

describe("持仓和计划的边界", () => {
  it("选择已保存预案，保留实际每股成本，缺预案再依次回落至待买预案和实盘持仓", () => {
    const read = (plans: Plan[], item?: ResearchPoolItem, book = journal) =>
      tacticalRecords(symbol, null, null, plans, item, book).source;
    expect(read([{ ...plan, target: null }, plan], pool)).toMatchObject({
      source: "plan",
      levels: { cost: 94.19, ...levels },
    });
    expect(read([{ ...plan, symbol: "600519.SH" }], pool)).toMatchObject({
      source: "pool",
      levels: { high: 91 },
    });
    expect(read([])).toMatchObject({ source: "position", levels: { cost: 94.19 } });
    expect(read([], undefined, { ...journal, account: "paper" })).toBeUndefined();
    expect(
      read([], undefined, { ...journal, positions: [{ ...journal.positions[0], quantity: 0 }] }),
    ).toBeUndefined();
    expect(tacticalRecords(symbol, plan.id, "old", [plan], pool, journal)).toMatchObject({
      expired: true,
      source: undefined,
    });
  });
  it("自动出现不改写图上计划，前复权只展示入口，隐私、选区和静音均遮挡", () => {
    signIn();
    client.setQueryData(["personal-plans", owner, false, false], [plan]);
    expect(layer(false)).toMatchObject({ hint: true, layer: undefined });
    expect(layer(true).layer?.source?.source).toBe("plan");
    expect(state().chartPlan).toBeNull();
    expect(layer(true, true, true).layer).toBeUndefined();
    expect(layer(false, false)).toMatchObject({ hint: false, layer: undefined });
    dismissTactical();
    expect(layer(true)).toMatchObject({ hint: false, layer: undefined });
    expect(layer(false).hint).toBe(false);
    state().setTacticalMutedSymbol("600519.SH");
    expect(layer(true).layer?.source?.source).toBe("plan");
    state().setTacticalAutoHud(false);
    expect(layer(true).layer).toBeUndefined();
    state().setChartPlan("recent");
    expect(layer(true).layer?.chosen).toEqual(plan);
  });
  it("游客可以空白推演，实名资料不会从缓存进入游客画布", () => {
    client.setQueryData(["personal-plans", owner, false, false], [plan]);
    expect(layer(true).layer).toBeUndefined();
    state().setChartPlan("draft");
    expect(layer(true).layer).toMatchObject({ owner: undefined, pool: undefined, source: undefined });
    expect(layer(false).layer).toBeUndefined();
  });
  it("自动开关随设备保留，单股静音只在本次会话有效", () => {
    signIn();
    expect(state().tacticalAutoHud).toBe(true);
    state().toggleTacticalAutoHud();
    state().setTacticalMutedSymbol(symbol);
    const persisted = useTerminalStore.persist.getOptions().partialize?.(state());
    expect(persisted).toMatchObject({ tacticalAutoHud: false });
    expect(persisted).not.toHaveProperty("tacticalMutedSymbol");
    performLocalLogout();
    expect(state()).toMatchObject({ tacticalAutoHud: false, tacticalMutedSymbol: null });
  });
});

describe("看盘快捷键", () => {
  function bindKeyboard() {
    const keyboard = new EventTarget();
    vi.stubGlobal("window", keyboard);
    const querySelector = vi.fn().mockReturnValue(null);
    vi.stubGlobal("document", { querySelector });
    vi.mocked(useEffect).mockClear();
    function Keyboard() {
      useGlobalShortcuts();
      return null;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Keyboard />
      </QueryClientProvider>,
    );
    const dispose = vi.mocked(useEffect).mock.calls.at(-1)?.[0]();
    const press = (extra = {}) => {
      const event = Object.assign(new Event("keydown", { cancelable: true }), { key: "t" }, extra);
      Object.defineProperty(event, "target", { value: { closest: () => null, tagName: "BODY", ...extra } });
      keyboard.dispatchEvent(event);
      return event.defaultPrevented;
    };
    return { press, querySelector, unbind: () => dispose?.() };
  }

  it("T 从前复权周线切至不复权日线，再按退出并静音，移除监听后无动作", () => {
    const { press, unbind } = bindKeyboard();
    useTerminalStore.setState({ klinePeriod: "week", klineAdjustMode: "qfq" });
    expect(press()).toBe(true);
    expect(state()).toMatchObject({ chartPlan: "draft", klinePeriod: "day", klineAdjustMode: "none" });
    expect(press({ key: "T" })).toBe(true);
    expect(state()).toMatchObject({ chartPlan: null, tacticalMutedSymbol: symbol });
    unbind();
    expect(press()).toBe(false);
  });
  it("已自动展示时先切回纯裸K，重开复用已保存的预案", () => {
    signIn();
    client.setQueryData(["personal-plans", owner, false, false], [plan]);
    useTerminalStore.setState({ klinePeriod: "day", klineAdjustMode: "none" });
    const { press } = bindKeyboard();
    press();
    expect(state().tacticalMutedSymbol).toBe(symbol);
    press();
    expect(state()).toMatchObject({ tacticalMutedSymbol: null, chartPlan: "recent" });
  });
  it("编辑、长按、弹窗、抽屉、隐私、美股和非看盘界面均不接管 T", () => {
    const { press, querySelector } = bindKeyboard();
    for (const fields of [
      { tagName: "INPUT" },
      { isContentEditable: true },
      { repeat: true },
      { ctrlKey: true },
    ])
      expect(press(fields)).toBe(false);
    querySelector.mockReturnValueOnce({});
    expect(press()).toBe(false);
    const original = state();
    for (const patch of [
      { notificationDrawerOpen: true },
      { quickFillOpen: true },
      { privacyMode: true },
      { hideResearch: true },
      { hideSymbols: true },
      { marketMode: "US" },
      { activeView: "theme" },
    ] as const) {
      useTerminalStore.setState({ ...original, ...patch });
      expect(press()).toBe(false);
      expect(state().chartPlan).toBeNull();
    }
  });
});
