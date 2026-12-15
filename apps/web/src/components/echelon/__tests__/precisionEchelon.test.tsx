import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse, RollingDayPulse, UniversalKlineResponse } from "@/types/terminal";
import { EchelonWorkspace } from "../EchelonWorkspace";
import { LadderFunnelMap } from "../LadderFunnelMap";
import { LadderStockTile, useLadderTactical } from "../LadderStockTile";

vi.mock("next/navigation", () => ({ usePathname: () => "/echelon" }));

const day = "2026-12-11";
const symbol = "600410.SH";
const stock = {
  symbol, name: "样本甲", theme_id: "one", theme_name: "样本板块", board_count: 3, tier_role: "龙头",
  drv_class: "hard", drv_label: "硬科技", seal_time: "09:25", seal_amount_yi: 1, pct_chg: 10,
  turnover_yi: 4, promotion_status: "", note: "样本说明",
};
const data: EchelonResponse = {
  trade_date: day,
  ladder_tiers: [
    { tier_label: "三板", stocks: [stock] },
    { tier_label: "首板", stocks: [{ ...stock, symbol: "000001.SZ", board_count: 1, drv_class: "pos" }] },
    { tier_label: "趋势", stocks: [{ ...stock, symbol: "000002.SZ", board_count: 0, drv_class: "meta" }] },
  ],
  evo_dates: [],
  evo_matrix: [{ ...stock, days: [
    { board_count: 2, status: "LIMIT_UP", pct_chg: 10 },
    { board_count: 0, status: "BROKEN", pct_chg: -3 },
  ] }],
  sankey: { nodes: [], links: [] }, treemap: { name: "", children: [] },
};
const actions = { onQuickBattlePlan: vi.fn(), onSelectStock: vi.fn(), onContextMenuStock: vi.fn() };

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(), activeView: "echelon", dayIdx: 0, rollingDays: [{ iso: day } as RollingDayPulse],
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function launchHook(historical = false) {
  let launch: ReturnType<typeof useLadderTactical>["onTactical"];
  function Probe() {
    launch = useLadderTactical(day, historical).onTactical;
    return null;
  }
  renderToStaticMarkup(<Probe />);
  return launch;
}

describe("涨停梯队工作区", () => {
  it("时间轨只显示四个视角、交易日历与连板梯队骨架", () => {
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><EchelonWorkspace /></QueryClientProvider>);
    expect(html).toContain('data-workspace-skeleton="ladder"');
    expect(html).not.toMatch(/正在构建主力资金流向图|正在构建板块强弱热力图|切换市场研究视图|主线雷达/);
    expect(html).toMatch(/晋级漏斗.*连板明细.*五日晋级.*异动推演.*打开交易日历/);
  });

  it("经典模式保留市场导航、四个视角和同一行的交易日历", () => {
    useTerminalStore.setState({ navMode: "classic" });
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><EchelonWorkspace /></QueryClientProvider>);
    expect(html.match(/<nav /g)).toHaveLength(1);
    const nav = html.match(/<nav .*?<\/nav>/)?.[0] ?? "";
    expect(nav).toContain("h-9");
    expect(nav).toContain('aria-current="page"');
    for (const label of ["主线雷达", "涨停梯队", "产业全景", "跨市场", "晋级漏斗", "连板明细", "五日晋级", "异动推演", "打开交易日历"]) {
      expect(nav).toContain(label);
    }
    expect(nav.match(/role="tab"/g)).toHaveLength(4);
    const route = readFileSync(resolve(__dirname, "../../../app/(terminal)/echelon/page.tsx"), "utf8");
    expect(route).not.toContain("MarketSubnav");
  });

  it("保留断层、趋势和断板分流，明细与漏斗都提供独立推演及入池按钮", () => {
    const html = renderToStaticMarkup(<LadderFunnelMap data={data} {...actions} onTactical={vi.fn()} />);
    expect(html.match(/data-tier="\d+"/g)).toEqual(['data-tier="3"', 'data-tier="2"', 'data-tier="1"']);
    for (const token of ["divide-y divide-hairline", "border-l-2", "border-l-up", "border-l-down", "border-l-gold",
      "border-l-purpleWarn", "梯队断层", "平行趋势容量中军", "炸板/断板", "封09:25"]) expect(html).toContain(token);
    expect(html.match(/aria-label="战术推演"/g)).toHaveLength(3);
    const detail = renderToStaticMarkup(<LadderStockTile stock={stock} detail {...actions} onTactical={vi.fn()} />);
    expect(detail).toContain('aria-label="战术推演"');
    expect(detail).toContain('aria-label="加入待买预案"');
    expect(detail).toContain(stock.note);
    expect(detail).toContain("pgc-tile-actions");
    expect(detail).toContain("pgc-quiet-actions");
    const busy = renderToStaticMarkup(
      <LadderStockTile stock={stock} pendingSymbol={symbol} {...actions} onTactical={vi.fn()} />
    );
    expect(busy).toContain('aria-busy="true"');
    expect(busy).not.toContain("pgc-quiet-actions");
    expect(useTerminalStore.getState().tacticalSeed).toBeNull();
  });

  it("点击才读取同日不复权价格并在看盘打开战术草稿", async () => {
    const kline = vi.spyOn(api, "kline").mockResolvedValue({
      symbol, period: "day", latest_trade_date: day, quote: { price: 23.48 },
    } as UniversalKlineResponse);
    const launch = launchHook();
    expect(kline).not.toHaveBeenCalled();
    await launch?.(symbol);
    expect(kline).toHaveBeenCalledWith(symbol, "day", "6m", { adjust: "none" });
    expect(useTerminalStore.getState()).toMatchObject({
      activeView: "watch", chartPlan: "draft", tacticalSeed: { symbol, high: 23.48, sourceLabel: "梯队推演" },
    });
  });

  it("回看和隐私模式隐藏推演，缺价、错股、过期行情及异步切页不带入战术带", async () => {
    expect(launchHook(true)).toBeUndefined();
    useTerminalStore.setState({ hideResearch: true });
    expect(launchHook()).toBeUndefined();
    useTerminalStore.setState({ hideResearch: false });
    const launch = launchHook();
    const kline = vi.spyOn(api, "kline");
    for (const patch of [{ quote: { price: 0 } }, { symbol: "000001.SZ" }, { latest_trade_date: "2026-12-10" }, { adj_applied: true }]) {
      kline.mockResolvedValueOnce({ symbol, period: "day", latest_trade_date: day, quote: { price: 12 }, ...patch } as UniversalKlineResponse);
      await launch?.(symbol);
      expect(useTerminalStore.getState().tacticalSeed).toBeNull();
    }
    kline.mockResolvedValueOnce({ symbol, period: "day", latest_trade_date: day, quote: { price: 12 } } as UniversalKlineResponse);
    const pending = launch?.(symbol);
    useTerminalStore.setState({ activeView: "theme" });
    await pending;
    expect(useTerminalStore.getState().tacticalSeed).toBeNull();
  });
});
