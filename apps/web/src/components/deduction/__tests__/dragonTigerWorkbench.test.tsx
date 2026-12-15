import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type {
  DragonTigerSeatRow, DragonTigerSection, DragonTigerStockItem, RollingDayPulse, UniversalKlineResponse,
} from "@/types/terminal";
import { DragonTigerPanel } from "../DragonTigerPanel";
import { HotmoneyHoldingsPanel } from "../HotmoneyHoldingsPanel";
import { boardRows, seatBalance } from "../lhbHelpers";

const day = "2026-12-11";
const seat: DragonTigerSeatRow = {
  role_type: "HOT", trader_name: "样本席", seat_name: "示例营业部", buy_wan: 4200, sell_wan: 50, net_wan: 4150,
  auth_grade: "HIGH", auth_label: "高可信", auth_reason: "席位匹配", auth_tone: "up",
};
const stock: DragonTigerStockItem = {
  symbol: "600410.SH", code: "600410", name: "样本甲", industry: "制造", close: 0, pct_chg: 3,
  turnover_rate: 9, amount_yi: 1, lhb_buy_yi: 1, lhb_sell_yi: 0.18, lhb_net_yi: 0.82, lhb_ratio_pct: 10,
  lhb_amount_yi: 1.18, reason: "当日换手", has_seats: true, category: "inst", structure_tag: "机构合力",
  structure_tone: "optic", verdict: "甲股判断", hot_money_tags: [], inst_net_wan: 5000, lasa_buy_wan: 0,
  lasa_seat_count: 0, high_conf_hot_count: 0, suspect_seat_count: 0, quant_seat_count: 0, spoof_warning: "",
  buy_seats: [], sell_seats: [],
};
const second: DragonTigerStockItem = {
  ...stock, symbol: "000001.SZ", code: "000001", name: "样本乙", industry: "银行", pct_chg: 9.8, lhb_net_yi: 0.23,
  category: "hotmoney", structure_tag: "游资合力", structure_tone: "up", verdict: "乙股判断", spoof_warning: "谨慎核对",
  buy_seats: [seat], sell_seats: [{ ...seat, trader_name: "", seat_name: "示例卖方", sell_wan: 1850 }],
};
const data: DragonTigerSection = {
  data_date: day, has_seat_detail: true, listed_stocks: [second, stock],
  summary_stats: { total_stocks: 2, hotmoney_buy_stocks: 1, inst_buy_stocks: 1, lasa_warn_stocks: 0,
    suspect_warn_stocks: 0, active_traders_count: 1, high_conf_traders_count: 1 },
  active_traders: [{ ...seat, name: seat.trader_name, style_note: "", action_tag: "主买进攻", net_buy_wan: 4150,
    high_conf_count: 1, suspect_count: 0, stocks: [{ ...second, ...seat, side_label: "买" }] }],
};
const actions = { onSelectStock: vi.fn(), onAddToPlan: vi.fn(), onChangeSub: vi.fn(), sopPicks: [] };
const dossier = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "review", openSeatDossier: dossier,
    rollingDays: [{ iso: day } as RollingDayPulse], dayIdx: 0 });
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function buttonText(children: React.ReactNode): string {
  return React.Children.toArray(children).map((child) =>
    React.isValidElement<{ children: React.ReactNode }>(child) ? buttonText(child.props.children) : String(child)
  ).join("");
}

// Exercise actual handlers through React's synchronous render-phase updates, with no browser dependencies.
function board(steps: string[] = [], historical = false) {
  const spy = vi.spyOn(React, "createElement");
  function action(label: string) {
    const found = spy.mock.calls.find(([tag, props, ...children]) => tag === "button" && (
      (props as { "aria-label"?: string })?.["aria-label"] === label ||
      buttonText(children).includes(label)
    ));
    const handler = (found?.[1] as { onClick?: () => void } | undefined)?.onClick;
    if (!handler) throw new Error("缺少按钮 " + label);
    return handler;
  }
  function Probe() {
    spy.mockClear();
    const ui = DragonTigerPanel({ ...actions, hotmoneySub: "lhb", data, historical });
    const next = steps.shift();
    if (next) action(next)();
    return ui;
  }
  const html = renderToStaticMarkup(<Probe />);
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  return { html, action, restore: () => spy.mockRestore() };
}

describe("龙虎榜工作台", () => {
  it("两种视图共用一条 36 像素工具栏，首行自动验真", () => {
    const { html, action } = board();
    const holdings = renderToStaticMarkup(<HotmoneyHoldingsPanel {...actions} hotmoneySub="holdings" />);
    for (const view of [html, holdings]) {
      expect(view.match(/<nav /g)).toHaveLength(1);
      expect(view).toMatch(/<nav .*h-9.*当日龙虎榜.*游资持仓榜.*席位胜率榜.*<\/nav>/);
      expect(view).not.toContain("panel-card");
    }
    expect(holdings).toMatch(/个股持仓.*游资组合.*估算现值.*原始净额/);
    expect(html).toMatch(/<aside .*样本甲.*甲股判断/);
    expect(html).toContain('data-preview-symbol="600410.SH" data-stock-name="样本甲"');
    action("席位胜率榜")();
    expect(actions.onChangeSub).toHaveBeenCalledWith("seats");
    action("游资持仓榜")();
    expect(actions.onChangeSub).toHaveBeenCalledWith("holdings");
  });

  it("游资筛选选中参与个股，点击席位战绩、营业部和卖方调用正确的档案", () => {
    const view = board(["样本席"]);
    expect(view.html).not.toContain("样本甲");
    expect(view.html).toMatch(/<aside .*样本乙.*乙股判断.*谨慎核对.*示例营业部.*示例卖方/);
    view.action("查12日战绩")();
    view.action("示例营业部")();
    view.action("示例卖方")();
    expect(dossier.mock.calls).toEqual([["样本席"], ["样本席"], ["示例卖方"]]);
    view.restore();
    for (const clear of ["全部席位", "样本席"]) {
      const reset = board(["样本席", clear]);
      expect(reset.html).toContain("样本甲");
      expect(reset.html).not.toContain("查12日战绩");
      reset.restore();
    }
  });

  it("选中另一行后展示净差，重新排序保持所选标的，看图与加计划互相独立", () => {
    const { html, action } = board(["样本乙", "涨跌幅"]);
    expect(html).toMatch(/<aside .*样本乙.*买五总额.*\+4,200万.*净差.*\+2,350万.*卖五总额.*-1,850万/);
    expect(html).toContain("-1,850万");
    action("看走势")();
    action("+计划")();
    expect(actions.onSelectStock).toHaveBeenCalledWith(second.symbol);
    expect(actions.onAddToPlan).toHaveBeenCalledWith(second.symbol, second.name);
  });

  it("题材与席位交叉筛选，包含仅在卖方明细中出现的席位", () => {
    const match = boardRows({ ...data, listed_stocks: [{ ...stock, sell_seats: [seat] }, second] },
      { trader: "样本席", category: "all", query: "制造", sort: "pct_chg", ascending: true });
    expect(match.map((row) => row.symbol)).toEqual([stock.symbol]);
  });

  it("只累计各自前五，零成交不产生虚假比例和非有限值", () => {
    expect(seatBalance(stock)).toEqual({ buy: 0, sell: 0, net: 0, buyPct: 0 });
    expect(seatBalance({ buy_seats: Array(6).fill(seat), sell_seats: [{ ...seat, sell_wan: NaN }] }))
      .toEqual({ buy: 21000, sell: 0, net: 21000, buyPct: 100 });
    expect(seatBalance(second).buyPct).toBeCloseTo(4200 / 6050 * 100);
    expect(board().html).not.toContain("width:50%");
  });

  it("仅点击时核对当日未复权价格，历史和隐私模式隐藏入口", async () => {
    const kline = vi.spyOn(api, "kline").mockResolvedValue({
      symbol: stock.symbol, period: "day", latest_trade_date: day, quote: { price: 21.52 },
    } as UniversalKlineResponse);
    const historical = board([], true);
    expect(historical.html).not.toContain("战术推演");
    historical.restore();
    useTerminalStore.setState({ privacyMode: true });
    const hidden = board();
    expect(hidden.html).not.toContain("战术推演");
    hidden.restore();
    useTerminalStore.setState({ privacyMode: false });
    const { action } = board();
    expect(kline).not.toHaveBeenCalled();
    await action("战术推演")();
    expect(kline).toHaveBeenCalledWith(stock.symbol, "day", "6m", { adjust: "none" });
    expect(useTerminalStore.getState().tacticalSeed).toMatchObject({ symbol: stock.symbol, high: 21.52 });
  });
});
