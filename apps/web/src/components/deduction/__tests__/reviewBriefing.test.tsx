import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ApiError } from "@/lib/httpClient";
import { todayPlanQuery } from "@/lib/todayPlan";
import { updateStockList } from "@/lib/stockLists";
import type { HotmoneyReviewPayload } from "@/types/review";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));

const day = "2026-12-03";
const stock = { symbol: "600001.SH", name: "样本甲", code: "600001", pct_chg: 3, close: 10, industry: "算力" };
const text = "一、市场情绪\n二、主线方向\n三、五大资金阵营\n四、次日 3+1 分层关注池\n五、成交纪律";
const names = ["真机构", "北向通道", "高可信游资", "量化·假机构", "拉萨散户"];
const pick = { ...stock, badges: ["共振"], evidence: "主力净买", watch_anchor: "先看承接", risk_line: "跌破则放弃" };
const data = {
  trade_date: day,
  emotion_header: { stage_label: "分歧", temperature: 40, pulse_metrics: {}, cycle_15d: [] },
  mainline_and_height: { mainlines: [], height_battle: { space_dragons: [] } },
  noodle_warnings: { noodle_stats: {} },
  play_script: { full_review_text: text, anchors: [] },
  capital_camps: {
    data_date: day, has_lhb_data: true, dominant_style: "机构趋势主导", dominant_summary: "资金回流",
    camps: names.map((camp_label, i) => ({
      camp_key: String(i), camp_label, buy_yi: 3, sell_yi: 1, net_yi: 2, stock_count: 1,
      top_themes: ["算力"], top_stocks: [stock],
    })),
    multi_day_accumulations: [{ ...stock, days_count: 2, camp_tags: ["真机构"], cum_net_yi: 1.81, evidence: "近3日两天净买" }],
    resonance_locks: [{ ...stock, inst_net_yi: 1, hot_net_yi: .5, evidence: "同日净买" }],
    capital_traps: [], sector_money_resonance: [],
  },
  focus_watchlist: {
    tier_a: [pick], tier_b: [{ ...pick, name: "样本乙", symbol: "600002.SH" }],
    tier_c: [{ ...pick, name: "样本丙", symbol: "600003.SH", watch_anchor: "09:25 温和放量" }],
    avoid_zone: [{ ...stock, name: "风险股", symbol: "600004.SH", tags: ["买盘集中"], reason: "严防接力", risk_line: "放弃" }],
    summary: { emotion_stance: "控制仓位" },
  },
} as unknown as HotmoneyReviewPayload;

let client: QueryClient;
const onSelectStock = vi.fn();
const pushToast = vi.fn();

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "review", pushToast });
  useAuthStore.setState({
    authUser: { user_id: "test", username: "test", role: "member", display_name: "测试" },
    accessToken: "test",
  });
});

afterEach(() => {
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function render(historical = false, payload = data) {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <ReviewOverviewFlow tradeDate={day} historical={historical} panoramic={payload} sopPicks={[]}
      onSelectDate={vi.fn()} onSelectStock={onSelectStock} onAddToPlan={vi.fn()} onJumpTheme={vi.fn()} />
  </QueryClientProvider>);
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
  spy.mockRestore();
  expect(html).not.toMatch(/NaN|undefined|Infinity|\[object Object\]|<select/);
  const click = (label: string, last = false) => {
    const matches = buttons.filter(([, , ...children]) => children.includes(label));
    const target = matches.at(last ? -1 : 0);
    if (!target) throw new Error(label);
    return (target[1] as { onClick: () => unknown }).onClick();
  };
  return { html, click };
}

describe("每日盘后实战简报", () => {
  it("保留五段顺序、五个阵营、3日连买、共振和四层观察，风险股只看详情", () => {
    const { html, click } = render();
    expect(html).toMatch(/每日盘后实战简报.*市场情绪与量能.*主线方向与连板高度.*五大资金阵营.*次日 3\+1.*当日回撤跌停/s);
    expect(html.match(/data-camp=/g)).toHaveLength(5);
    for (const name of names) expect(html).toContain(name);
    expect(html).toMatch(/3 日连续加仓.*\+1.81 亿.*同日净买.*未见明显异常排雷样本/);
    expect(html).toMatch(/A 合力核心.*B 趋势低吸.*C 竞价弱转强.*避雷区.*控制仓位.*先看承接.*09:25 温和放量/);
    const avoid = html.split('aria-label="避雷区"')[1].split("</section>")[0];
    expect(avoid).toMatch(/明日禁止接力.*风险股.*严防接力.*看详情/);
    expect(avoid).not.toMatch(/今日预案|推演|已在预案/);
    click("风险股");
    expect(onSelectStock).toHaveBeenCalledWith("600004.SH");
    expect(render(true).html).not.toContain(">推演</button>");
    expect(render(true).html).toContain("sub=lhb&amp;day=" + day);
  });

  it("一键复制完整五段原文", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    await render().click("一键复制简报");
    expect(writeText).toHaveBeenCalledWith(text);
  });

  it("关注池和资金区走同一今日预案请求并附上来源", async () => {
    const send = vi.fn().mockImplementation(async () => Response.json({ message: "已保存" }));
    vi.stubGlobal("fetch", send);
    await render().click("+ 今日预案");
    await render().click("+ 今日预案", true);
    expect(send).toHaveBeenCalledTimes(2);
    for (const [i, symbol] of [stock.symbol, "600003.SH"].entries()) {
      const [path, options] = send.mock.calls[i];
      expect(path).toMatch(/\/api\/v1\/plans\/today-desk\/quick-add$/);
      expect(options.method).toBe("POST");
      expect(JSON.parse(options.body)).toEqual({ symbols: [symbol], origin_tag: "复盘简报" });
    }
  });

  it("优先读今日预案，缺记录时回退编辑中标的，无席位不画资金条", () => {
    useTerminalStore.setState({ sopPicks: [stock.symbol] });
    expect(render().html).toContain('/plan?symbol=600001.SH');
    client.setQueryData([...todayPlanQuery("test", "test").queryKey], { items: [{ symbol: "600002.SH" }] });
    const { html } = render(false, { ...data, capital_camps: undefined });
    expect(html).toMatch(/席位尚未归档.*17:15.*plan\?symbol=600002.SH.*已在预案/);
    expect(html).not.toMatch(/data-camp=|plan\?symbol=600001.SH/);
  });

  it("额度提示直接透出，服务故障显示通用错误", async () => {
    const send = vi.fn().mockRejectedValueOnce(new ApiError("本月额度已用完", 429)).mockRejectedValueOnce(new ApiError("内部错误", 500));
    vi.stubGlobal("fetch", send);
    await updateStockList("plan", stock.symbol, stock.name, client);
    expect(pushToast).toHaveBeenLastCalledWith({ title: "本月额度已用完", tone: "warn" });
    await updateStockList("plan", stock.symbol, stock.name, client);
    expect(pushToast).toHaveBeenLastCalledWith({ title: "样本甲 未能确认保存，请刷新核对", tone: "warn" });
  });
});
