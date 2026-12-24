import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiSignalResult, ApiSignalReview } from "@pgc-ai/api-contract";
import { api } from "@/lib/api";
import { useSheetField } from "@/hooks/useSheetField";
import { ReadingPosition } from "@/stores/readingPosition";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload, RollingDayPulse, UniversalKlineResponse } from "@/types/terminal";
import { DeductionWorkspace } from "../DeductionWorkspace";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";
import { SignalReview } from "../SignalReview";
import { defaults, signalURL, type Settings } from "../signalModel";

const { search, setFilters } = vi.hoisted(() => ({ search: new URLSearchParams(), setFilters: vi.fn() }));
// Read the sheet's client snapshot on subsequent server renders, including named hook imports.
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));
vi.mock("next/navigation", () => ({ useSearchParams: () => search }));
vi.mock("@/components/theme/discoveryRoute", async (load) => ({
  ...await load<typeof import("@/components/theme/discoveryRoute")>(), setFilters,
}));

const day = "2025-11-10";
const origin = "2025-11-07";
const first: ApiSignalResult = {
  name: "样本甲", symbol: "300664.SZ", verdict: "hit", sources: ["首板跟踪"], change_pct: 2.5,
  reasons: ["换手达到留档条件", "板块强度回升"], missing_day: null,
};
const second: ApiSignalResult = {
  ...first, name: "样本乙", symbol: "000001.SZ", verdict: "missing", change_pct: null, reasons: [], missing_day: day,
};
const data: ApiSignalReview = {
  ...defaults, day, signal_day: origin, stage: "启动", state: "ready", selected: 10, total: 10,
  hit: 4, below: 5, missing: 1, missed: 3, universe: 25, comparable: 20, mean_pct: 1.25, market_mean_pct: -0.5,
  selected_bands: [1,1,1,1,1,1,1,1,1], market_bands: [2,2,2,3,3,2,2,2,2],
  rows: [first, second],
  strategies: [{ key: "first", name: "首板跟踪", count: 10, version: "1.2", paused: false, reduced: true, blocked: false }],
};
const leader = { ...first, boards: 2, pct_chg: 2.5, role: "先锋" };
const panoramic = {
  trade_date: day, emotion_header: { stage_key: "start", stage_label: "启动", temperature: 42,
    pulse_metrics: { up_count: 2, flat_count: 1, down_count: 3 }, cycle_15d: [{ iso: day }] },
  mainline_and_height: {
    mainlines: ["甲", "乙", "丙", "丁", "戊"].map((theme_name, index) => ({
      theme_name, roles: [leader], pct_chg: 1, main_net_yi: index * 2, catalyst_reason: "驱动依据",
    })),
    height_battle: { space_dragons: [{ ...second, boards: 3, seal_quality: "封单稳定" }] },
  },
  noodle_warnings: {
    noodle_stats: { broken_count: 1, dt_count: 1 }, loss_summary: "留意高位波动",
    limit_downs_and_nukes: [{ ...second, pct_chg: -10, trap_reason: "承接转弱" }],
  },
} as unknown as HotmoneyReviewPayload;

let client: QueryClient;
const actions = { onSelectStock: vi.fn(), onAddToPlan: vi.fn() };

beforeEach(() => {
  vi.clearAllMocks();
  for (const key of Array.from(search.keys())) search.delete(key);
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(), activeView: "review", dayIdx: 0, places: new ReadingPosition(),
    rollingDays: [{ iso: day, ceil: 3 } as RollingDayPulse],
  });
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function content(nodes: React.ReactNode): string {
  return React.Children.toArray(nodes).map((node) =>
    React.isValidElement<{children?: React.ReactNode}>(node) ? content(node.props.children) : String(node)
  ).join("");
}

// Capture the handlers of the rendered buttons, then render the same sheet again after an action.
function render(view: React.ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{view}</QueryClientProvider>);
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
  spy.mockRestore();
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  function button(label: string) {
    const match = buttons.find(([, props, ...children]) =>
      content(children) === label || (props as { "aria-label"?: string })?.["aria-label"]?.startsWith(label)
    );
    if (!match) throw Error("没有找到按钮 " + label);
    return match[1] as {
      onClick: () => void;
      onKeyDown: (event: { key: string; preventDefault: () => void }) => void;
    };
  }
  return { html, button };
}

function signals(patch: Partial<ApiSignalReview> = {}, historical = false, settings: Settings = defaults) {
  search.set("source", "archive");
  client.setQueryData(["strategy-review", signalURL(day, settings)], { ...data, ...patch });
  return render(<SignalReview day={day} historical={historical} selectDay={vi.fn()} {...actions} />);
}

function overview(historical = false) {
  return render(<ReviewOverviewFlow tradeDate={day} panoramic={panoramic} historical={historical}
    sopPicks={[]} onJumpTheme={vi.fn()} onSelectDate={vi.fn()} {...actions} />);
}

function ledger(historical = false) {
  return render(<SignalReview day={day} historical={historical} selectDay={vi.fn()} {...actions} />);
}

describe("复盘工作台", () => {
  it.each([["seats", "席位胜率榜"], ["holdings", "游资持仓榜"], ["lhb", "当日龙虎榜"], ["bad", "当日龙虎榜"]])(
    "游资深链 %s 使用单条工具栏，切换同步地址", (sub, label) => {
      search.set("tab", "hotmoney");
      search.set("sub", sub);
      const { html, button } = render(<DeductionWorkspace />);
      expect(html.match(/aria-label="游资龙虎榜视图"/g)).toHaveLength(1);
      expect(html).toMatch(new RegExp('aria-pressed="true"[^>]*>' + label + "</button>"));
      if (sub === "seats") {
        expect(html).toContain("席位胜率榜排序");
        expect(html).not.toContain("<select");
      }
      button("席位胜率榜").onClick();
      expect(setFilters).toHaveBeenCalledWith({ tab: "hotmoney", sub: "seats" });
      button("当日龙虎榜").onClick();
      expect(setFilters).toHaveBeenCalledWith({ tab: "hotmoney", sub: "lhb" });
    }
  );

  it("默认展示事后兑现，可按策略和日期筛选，切到留档后沿用严格核验", async () => {
    const row = { status: "ACTIVE", strategy_id: "first_board", strategy_name: "首板跟踪", verified_picks: 3,
      win_rate: 66.7, avg_close_pct: 1, big_noodle_rate: 33.3 };
    const strategy = { ...row, strategy_id: "vol_breakout", strategy_name: "温和放量", exit_mode: "split_trail" };
    const points = [{ trade_date: origin, disc_return_pct: 2.5, sh_return_pct: 1 }];
    client.setQueryData(["signals/performance", 45], {
      leaderboard: [row, strategy, { ...strategy, status: "SHADOW", strategy_name: "观察版本" }],
      benchmark_curve: points, equity_series: [{ ...row, points, label: "首板曲线" }],
    });
    const winner = {
      ...first, trade_date: origin, strategy_id: row.strategy_id, strategy_name: row.strategy_name, emotion_label: "启动",
      split_trail_ret_pct: 10.02, next_close_pct: 4, next_open_pct: 1.5, next_high_pct: 8, t3_close_pct: 6,
      outcome_status: "COMPLETE", reason_brief: "换手回升",
    };
    const loser = { ...winner, ...second, split_trail_ret_pct: null, next_close_pct: -6.8, exit_reason: "HARD_STOP", is_big_noodle: true };
    const pending = { ...winner, name: "今日入选", trade_date: day, outcome_status: "PENDING", split_trail_ret_pct: 99 };
    const summary = { verified: 2, total: 3, avg_primary_pct: 1.61, avg_close_pct: -1.4, win_rate: 50, noodles: 1 };
    client.setQueryData(["signals/history", 45, "", "ALL"], { summary, total: 3, items: [pending, winner, loser] });
    client.setQueryData(["signals/history", 45, row.strategy_id, "ALL"], {
      summary: { ...summary, verified: 1, total: 1, win_rate: 100 }, total: 1, items: [winner],
    });
    const { html, button } = ledger();
    expect(html).toContain("大面指平仓净亏至少4%");
    expect(html).not.toMatch(/<select|观察版本|99.00%|到期核验/);
    expect(html).toMatch(/aria-pressed="true">策略兑现账单.*原始收盘留档/);
    expect(html).toMatch(/综合胜率.*50.0%.*策略主均益.*\+1.61%.*核验信号数.*2 .*\/ 3.*大面风控率.*50.0%/);
    expect(html).toMatch(/首板曲线.*上证基准.*首板跟踪.*次日兑现.*温和放量.*波段跟踪/);
    expect(html).toMatch(/本窗口大肉领跑.*样本甲.*\+10.02%.*本窗口大面复盘.*样本乙.*盘中硬止损.*-6.80%/);
    expect(html).toMatch(/信号日明细.*已核验优先.*最新信号优先.*样本甲.*启动.*次日开盘.*次日最高.*次日收盘.*3日.*换手回升.*今日入选.*待核验/);
    expect(html).toContain("/research?symbol=300664.SZ&amp;day=" + origin + "&amp;cutoff=1");
    button("看走势").onClick();
    expect(actions.onSelectStock).toHaveBeenCalledWith(first.symbol, expect.objectContaining({
      day: origin, items: [first, second].map(({ symbol }) => expect.objectContaining({ symbol })),
    }));
    button("+ 明日观察").onClick();
    expect(actions.onAddToPlan).toHaveBeenCalledWith(first.symbol, first.name);
    expect(html.match(/>推演<\/button>/g)).toHaveLength(1);
    const kline = vi.spyOn(api, "kline").mockResolvedValue({
      symbol: first.symbol, period: "day", latest_trade_date: day, quote: { price: 6.11 },
    } as UniversalKlineResponse);
    await button("推演").onClick();
    expect(kline).toHaveBeenCalledWith(first.symbol, "day", "6m", { adjust: "none" });
    const narrowed = { ...loser, exit_reason: "EARLY_WEAK", split_trail_ret_pct: -2.25, primary_pct: -2.25, next_close_pct: -7.35 };
    client.setQueryData(["signals/history", 45, "", "ALL"], { summary: { ...summary, noodles: 0 }, total: 1, items: [narrowed] });
    expect(ledger().html).toContain("早期弱势提前离场");
    expect(ledger().html).not.toContain("EARLY_WEAK");
    expect(ledger().html).not.toMatch(/本窗口大面复盘.*样本乙.*-2.25%.*信号兑现明细/);
    client.setQueryData(["signals/history", 45, "", "ALL"], { summary, total: 3, items: [pending, winner, loser] });
    client.setQueryData(["signals/history", 45, "", "ALL", day], { summary, total: 3, items: [pending, winner, loser] });
    const dated = ledger(true);
    expect(dated.html).toContain("查看全窗口");
    expect(dated.html).not.toContain(">推演</button>");
    expect(dated.html.split("信号日明细")[1]).not.toContain("样本甲");
    dated.button(day + " 查看全窗口 ").onClick();
    expect(ledger(true).html.split("信号日明细")[1]).toContain("样本甲");
    button("筛选策略 首板跟踪").onClick();
    const selected = ledger();
    expect(selected.html).toMatch(/综合胜率.*100.0%/);
    expect(selected.html).not.toMatch(/样本乙|>推演<\/button>/);
    selected.button("筛选策略 首板跟踪").onClick();
    expect(ledger().html).toContain("样本乙");
    button("原始收盘留档").onClick();
    expect(setFilters).toHaveBeenCalledWith({ source: "archive" });
    search.set("source", "archive");
    expect(ledger().html).toContain("到期核验");
    ledger().button("策略兑现账单").onClick();
    expect(setFilters).toHaveBeenCalledWith({ source: "ledger" });
  });

  it("严格留档书签直达核验，空账单不会显示虚假胜率", () => {
    client.setQueryData(["signals/history", 45, "", "ALL"], { items: [], total: 0,
      summary: { verified: 0, total: 0, win_rate: 0, noodles: 0 } });
    expect(ledger().html).toMatch(/综合胜率.*—.*大面风控率.*—.*没有匹配的信号/);
    search.set("mode", "due");
    expect(ledger().html).toContain("到期核验");
    search.delete("mode");
    search.set("strategy", "vol_breakout");
    expect(ledger().html).toContain("到期核验");
    search.set("source", "ledger");
    expect(ledger().html).toContain("综合胜率");
  });

  it("从研判返回复盘复用当日报告，切换日期不展示前一日的内容", () => {
    client.setQueryData(["review", "cycle", day], {
      ...panoramic, dragon_tiger: { summary_stats: { total_stocks: 0 } },
    });
    const current = render(<DeductionWorkspace />).html;
    expect(current).toContain("次日计划 · 观察与执行清单");
    expect(current).toContain("留意高位波动");
    search.set("day", origin);
    expect(render(<DeductionWorkspace />).html).not.toContain("留意高位波动");
    client.setQueryData(["review", "cycle", origin], panoramic);
    expect(render(<DeductionWorkspace />).html).toContain("未取得所选日期的复盘资料");
  });

  it("忽略旧的账本偏好，主视图仅保留三个标签", () => {
    function Restore() {
      const [, save] = useSheetField("review/active", "overview");
      save("ledger");
      return <DeductionWorkspace />;
    }
    const { html } = render(<Restore />);
    expect(html.match(/role="tab"/g)).toHaveLength(3);
    expect(html).toMatch(/aria-selected="true".*复盘简报.*3板.*信号复盘.*游资龙虎榜/);
    expect(html).not.toContain("账本与剪藏");
  });

  it("剪藏独立显示，可直接返回复盘简报", () => {
    search.set("tab", "clips");
    const { html, button } = render(<DeductionWorkspace />);
    expect(html).not.toContain('role="tablist"');
    expect(html).toMatch(/观点剪藏.* · 外部复盘拆解与作者追踪/);
    expect(html).toContain('href="/trade"');
    expect(html).toContain("登录使用我的剪报");
    button("返回复盘简报").onClick();
    expect(setFilters).toHaveBeenCalledWith({ tab: "overview", sub: null });
  });

  it("旧书签分流到账本和剪藏，原有计划及行为记录保留在折叠区", () => {
    search.set("tab", "ledger");
    const { html } = render(<DeductionWorkspace />);
    expect(html).toContain("「账本与剪藏」已拆分为两个独立入口");
    expect(html).toMatch(/href="\/trade".*前往我的交易账本.*href="\/review\?tab=clips".*打开观点剪藏/);
    expect(html).toMatch(/<details[^>]*><summary.*查看旧版五格计划与行为记录（兼容入口）.*核心计划.*行为复盘.*<\/details>/);
    expect(html).not.toContain('role="tablist"');
  });

  it("总览只排前四个方向，可看图、加计划，点击推演才核对未复权价格", async () => {
    const kline = vi.spyOn(api, "kline").mockResolvedValue({
      symbol: first.symbol, period: "day", latest_trade_date: day, quote: { price: 6.11 },
    } as UniversalKlineResponse);
    const { html, button } = overview();
    expect(html).toMatch(/启动期.*42°.*从趋势图选择复盘日期.*当日主线 · 前 4 个方向/);
    expect(html.match(/title="驱动依据"/g)).toHaveLength(4);
    expect(html).toMatch(/连板高度风向标.*封单稳定.*当日回撤与跌停.*承接转弱/s);
    expect(html).toMatch(/次日计划 · 观察与执行清单.*查看当日集合竞价.*xl:col-span-7.*游资盘面研判与明日剧本.*xl:col-span-5.*个人明日执行计划.*当日成交/s);
    // The height leader also appears in the legacy limit-down list. Only the four safe roles can launch.
    expect(html.match(/>推演<\/button>/g)).toHaveLength(4);
    expect(html.split("连板高度风向标")[1].split("次日 3+1")[0]).not.toContain(">推演</button>");
    button(first.name).onClick();
    expect(actions.onSelectStock).toHaveBeenCalledWith(first.symbol, expect.objectContaining({
      items: [expect.objectContaining({ symbol: first.symbol })],
    }));
    button("+计划").onClick();
    expect(actions.onAddToPlan).toHaveBeenCalledWith(first.symbol, first.name);
    expect(overview(true).html).not.toContain(">推演</button>");
    expect(kline).not.toHaveBeenCalled();
    await button("推演").onClick();
    expect(kline).toHaveBeenCalledWith(first.symbol, "day", "6m", { adjust: "none" });
    expect(useTerminalStore.getState().tacticalSeed).toMatchObject({ symbol: first.symbol, sourceLabel: "复盘推演" });
  });

  it("分段条件、分布颜色、收益构成与涨跌筛选联动", () => {
    const { html, button } = signals();
    expect(html).not.toContain("<select");
    expect(html).toMatch(/aria-label="达标条件".*收涨.*涨幅 ≥ 3%.*涨幅 ≥ 5%/);
    expect(html).toContain("超额 +1.75%");
    expect(html).toMatch(/入选收益构成.*大肉 ≥\+3%.*33.3%.*小赚.*11.1%.*平\/小亏.*22.2%.*大面 ≤-3%.*33.3%/);
    const bands = html.split('aria-label="按涨跌幅筛选入选股"')[1].split("</div>")[0];
    expect(bands.match(/background:var\(--down\)/g)).toHaveLength(4);
    expect(bands.match(/background:var\(--up\)/g)).toHaveLength(4);
    expect(bands).toContain("background:var(--ink-2)");
    button("涨幅 3% 至不足 5%").onClick();
    const picked = signals({ band: 2 }, false, { ...defaults, band: 2 });
    expect(picked.html).toContain("清除涨跌筛选");
    picked.button("涨幅 3% 至不足 5%").onClick();
    const reset = signals();
    expect(reset.html).not.toContain("清除涨跌筛选");
    reset.button("涨幅 ≥ 5%").onClick();
    const target = signals({ target: "five" }, false, { ...defaults, target: "five" });
    expect(target.html).toMatch(/aria-pressed="true">涨幅 ≥ 5%/);
  });

  it("上下键切换常驻核验栏，看图携带可见队列和信号日，换页后选首行", () => {
    const view = signals();
    expect(view.html).toMatch(/全部策略.*排序降权.*股票 \/ 代码.*来源策略.*核验结论.*区间涨跌/);
    expect(view.html).toContain("width:50%;background:var(--up)");
    expect(view.html).toMatch(/<aside .*样本甲.*较同期可比.*\+3.00%.*换手达到留档条件.*板块强度回升/);
    expect(view.html).not.toContain("战术推演");
    expect(view.html).toContain("/research?symbol=300664.SZ&amp;day=" + origin + "&amp;cutoff=1");
    expect(view.html).toContain("/replay?focus=300664.SZ&amp;day=" + day + "&amp;cutoff=1");
    const preventDefault = vi.fn();
    view.button("样本甲300664首板跟踪+2.50%").onKeyDown({ key: "ArrowDown", preventDefault });
    expect(preventDefault).toHaveBeenCalledOnce();
    const next = signals();
    expect(next.html).toMatch(/<aside .*样本乙.*起缺少连续收盘依据，未计入平均涨跌/);
    next.button("看走势").onClick();
    expect(actions.onSelectStock).toHaveBeenCalledWith(second.symbol, expect.objectContaining({
      day: origin, items: [first, second].map(({ symbol }) => expect.objectContaining({ symbol })),
    }));
    next.button("+ 明日观察").onClick();
    expect(actions.onAddToPlan).toHaveBeenCalledWith(second.symbol, second.name);
    expect(signals({ rows: [first] }).html).toMatch(/<aside .*样本甲/);
    next.button("样本乙000001首板跟踪—").onKeyDown({ key: "ArrowUp", preventDefault });
    expect(signals().html).toMatch(/<aside .*样本甲/);
  });

  it("无可评样本不算收益，缺档不补漏选数", () => {
    const { html } = signals({ hit: 0, below: 0, missed: null, selected_bands: [], mean_pct: null, state: "gap" });
    expect(html).toContain("暂不计算覆盖率和漏选数");
    expect(html).toContain("入选股暂无可评样本");
    expect(html).not.toMatch(/入选收益构成|超额/);
  });

  it("新信号仅在当天、无截止日期时可推演，已有计划不能重复添加", async () => {
    signals().button("当日入选").onClick();
    const settings = { ...defaults, mode: "new" as const };
    const fresh = { ...settings, signal_day: day, rows: [{ ...first, verdict: "new" as const, change_pct: null }] };
    useTerminalStore.setState({ sopPicks: [first.symbol] });
    const kline = vi.spyOn(api, "kline").mockResolvedValue({
      symbol: first.symbol, period: "day", latest_trade_date: day, quote: { price: 6.11 },
    } as UniversalKlineResponse);
    const today = signals(fresh, false, settings);
    expect(today.html).toMatch(/战术推演.*已加计划/);
    expect(signals(fresh, true, settings).html).not.toContain("战术推演");
    expect(signals({ ...fresh, signal_day: origin }, false, settings).html).not.toContain("战术推演");
    expect(kline).not.toHaveBeenCalled();
    await today.button("战术推演").onClick();
    expect(kline).toHaveBeenCalledWith(first.symbol, "day", "6m", { adjust: "none" });
    expect(useTerminalStore.getState().tacticalSeed).toMatchObject({ symbol: first.symbol, sourceLabel: "信号推演" });
  });
});
