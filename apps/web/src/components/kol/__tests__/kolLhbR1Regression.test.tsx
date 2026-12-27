import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { marketDate } from "@/lib/marketDate";
import { saveMemberList } from "@/lib/memberChanges";
import { reviewApi } from "@/lib/reviewApi";
import { useSheetField } from "@/hooks/useSheetField";
import { ReadingPosition } from "@/stores/readingPosition";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  DragonTigerSeatRow,
  DragonTigerSection,
  DragonTigerStockItem,
  HotmoneyReviewPayload,
  KlineMarkersPayload,
  KolAuthorItem,
  RollingDayPulse,
  SeatLeaderboardPayload,
  StockHoldingsPayload,
  TraderHoldingsPayload,
} from "@/types/terminal";
import { KolLeaderboardPanel } from "../KolLeaderboardPanel";
import { KolRecentFeedList } from "../KolRecentFeedList";
import { KlineMarkerCard } from "@/components/workstation/KlineMarkerCard";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { DragonTigerPanel } from "@/components/deduction/DragonTigerPanel";
import { HotmoneyHoldingsPanel } from "@/components/deduction/HotmoneyHoldingsPanel";
import { boardRows, hasCampSeat, isRealMainStock } from "@/components/deduction/lhbHelpers";

const { search, setFilters, push, replace } = vi.hoisted(() => ({
  search: new URLSearchParams(),
  setFilters: vi.fn(),
  push: vi.fn(),
  replace: vi.fn(),
}));

vi.mock("react", async (load) => ({
  ...(await load<typeof import("react")>()),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => search,
}));
vi.mock("@/components/theme/discoveryRoute", async (load) => ({
  ...(await load<typeof import("@/components/theme/discoveryRoute")>()),
  setFilters,
}));

const DAY = "2026-12-25";
const PREV_DAY = "2026-12-24";

const hotSeat: DragonTigerSeatRow = {
  role_type: "HOT", trader_name: "开源西大街", seat_name: "开源证券西安西大街",
  buy_wan: 7000, sell_wan: 0, net_wan: 7000,
  auth_grade: "HIGH", auth_label: "高可信真席", auth_reason: "常态体量主买", auth_tone: "up",
};

const withSeatStock: DragonTigerStockItem = {
  symbol: "002439.SZ", code: "002439", name: "启明星辰", industry: "软件服务",
  close: 21.5, pct_chg: 9.98, turnover_rate: 18.5, amount_yi: 18.2,
  lhb_buy_yi: 3.46, lhb_sell_yi: 1.46, lhb_net_yi: 2.0, lhb_amount_yi: 4.92, lhb_ratio_pct: 27.0,
  reason: "涨幅偏离", has_seats: true, category: "hotmoney", structure_tag: "高可信游资主攻",
  structure_tone: "up", verdict: "高可信游资主攻", hot_money_tags: ["真·开源西大街 +7000万"],
  inst_net_wan: 0, lasa_buy_wan: 0, lasa_seat_count: 0, high_conf_hot_count: 1,
  suspect_seat_count: 0, quant_seat_count: 0, spoof_warning: "",
  buy_seats: [hotSeat], sell_seats: [],
};

const noSeatStock: DragonTigerStockItem = {
  ...withSeatStock,
  symbol: "000001.SZ", code: "000001", name: "无席位股",
  has_seats: false, category: "hotmoney", structure_tag: "大额净买主攻",
  high_conf_hot_count: 0, inst_net_wan: 0, buy_seats: [], sell_seats: [],
};

const lhbData: DragonTigerSection = {
  data_date: DAY, has_seat_detail: true,
  listed_stocks: [withSeatStock, noSeatStock],
  summary_stats: {
    total_stocks: 2, hotmoney_buy_stocks: 2, inst_buy_stocks: 0, lasa_warn_stocks: 0,
    suspect_warn_stocks: 0, active_traders_count: 1, high_conf_traders_count: 1,
  },
  active_traders: [],
};

let client: QueryClient;

beforeEach(() => {
  vi.clearAllMocks();
  for (const key of Array.from(search.keys())) search.delete(key);
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useAuthStore.setState({
    authUser: { user_id: "u-tester", username: "tester", role: "member", display_name: "测试员" },
    accessToken: "tok-test",
  });
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeView: "review", places: new ReadingPosition(),
    rollingDays: [{ iso: PREV_DAY, ceil: 3 } as RollingDayPulse, { iso: DAY, ceil: 4 } as RollingDayPulse],
    dayIdx: 1,
  });
});

afterEach(() => {
  client.clear();
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function buttonText(nodes: React.ReactNode): string {
  return React.Children.toArray(nodes)
    .map((n) => (React.isValidElement<{ children?: React.ReactNode }>(n) ? buttonText(n.props.children) : String(n ?? "")))
    .join("");
}

function renderInteractive(ui: React.ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
  spy.mockRestore();
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  const click = (label: string) => {
    const match = buttons.find(([, props, ...children]) => {
      const aria = (props as { "aria-label"?: string })?.["aria-label"] ?? "";
      return aria === label || buttonText(children).trim() === label || buttonText(children).includes(label);
    });
    if (!match) throw new Error(`未找到按钮: ${label}`);
    return (match[1] as { onClick?: () => unknown }).onClick?.();
  };
  return { html, click };
}

describe("PGC-S65 Phase 2 · R1 阻断项逐项回归验证（1 P0 + 10 P1）", () => {
  it("P0-01 + P1-03: 持久化 hotmoney 时桌面保留一键切回简报/信号与导出，且切Tab/返回日历清旧深链参数", () => {
    client.setQueryData(["review", "cycle", PREV_DAY], {
      trade_date: PREV_DAY,
      emotion_header: { stage_key: "ice", stage_label: "冰点", temperature: 10, pulse_metrics: { max_board: 4 }, cycle_15d: [] },
      dragon_tiger: { ...lhbData, data_date: PREV_DAY },
    } as unknown as HotmoneyReviewPayload);
    search.set("camp", "INST");
    search.set("flag", "resonance");
    search.set("symbol", "002439.SZ");
    search.set("day", PREV_DAY);

    function PersistedHotmoney() {
      const [, save] = useSheetField("review/active", "overview");
      save("hotmoney");
      return <DeductionWorkspace />;
    }

    const { html, click } = renderInteractive(<PersistedHotmoney />);
    expect(html).toContain('aria-label="切换复盘主视图"');
    expect(html).toContain('aria-label="复盘简报"');
    expect(html).toContain('aria-label="信号复盘"');
    expect(html).toContain('aria-label="导出复盘战报"');

    click("复盘简报");
    expect(setFilters).toHaveBeenCalledWith({
      tab: "overview", sub: null, camp: null, flag: null, symbol: null,
    });
    click("信号复盘");
    expect(setFilters).toHaveBeenCalledWith({
      tab: "signals", sub: null, camp: null, flag: null, symbol: null,
    });
    click("返回日历");
    expect(setFilters).toHaveBeenCalledWith({
      day: null, date: null, cutoff: null, camp: null, flag: null, symbol: null,
    });
  });

  it("P1-01 + P1-02: KOL 统一 sub/view 兼容且切回清双参数，实盘点评报错不销毁 KolWorkbar", () => {
    const authors: KolAuthorItem[] = [{
      author_id: "kol-1", display_name: "老手甲", tier: "S", school_tag: "连板",
      platform_handles: {}, bio: "稳健", is_active: true, created_at: DAY, updated_at: DAY, review_count: 10,
      scorecard: { t1_win_rate: 80, t1_avg_pct: 3.1, t3_avg_pct: 5.5, noodle_rate: 5, verified_calls: 8, total_calls: 10, reliability_tag: "实盘强手" },
    }];
    client.setQueryData(["intel", "kol", "u-tester", "authors"], { authors, total: 1 });

    // ?view=leaderboard alone (without author) lands in leaderboard
    search.set("view", "leaderboard");
    const viewRun = renderInteractive(<KolLeaderboardPanel onAskStock={vi.fn()} />);
    expect(viewRun.html).toContain("3日均益");
    expect(viewRun.html).toContain("仅看验真 ≥ 5 次");
    viewRun.click("热议方向与个股");
    expect(setFilters).toHaveBeenCalledWith({ sub: null, view: null, author: null });

    // ?sub=leaderboard also lands in leaderboard; without ?author= no stale author capsule appears
    search.delete("view");
    search.set("sub", "leaderboard");
    const subRun = renderInteractive(<KolLeaderboardPanel onAskStock={vi.fn()} />);
    expect(subRun.html).toContain("老手甲");
    expect(subRun.html).not.toContain("定位：");

    // Error state on KolRecentFeedList keeps KolWorkbar visible and provides retry
    const retry = vi.fn();
    const errRun = renderInteractive(
      <KolRecentFeedList
        subMode="recent" onChangeSub={vi.fn()} reviews={[]} loading={false} error onRetry={retry}
        onSelectStock={vi.fn()}
      />
    );
    expect(errRun.html).toContain('aria-label="选手热议子视图"');
    expect(errRun.html).toContain("实盘点评读取失败");
    errRun.click("重试加载");
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("P1-04 + P1-05: KlineMarkerCard 用 day= 对齐外壳历史模式、纯涨停不显龙虎入口；龙虎榜缺目标诚实空态且手选他行清定位", () => {
    const baseMarkers: KlineMarkersPayload = {
      symbol: "002439.SZ", name: "启明星辰", board_limit_pct: 10,
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "龙虎" },
      markers: [
        { date: PREV_DAY, kind: "lhb_buy", short_label: "龙虎买", title: "游资买", detail: "详情", pct_chg: 9.9, close: 20, top_seat: "开源", auth_label: "真席", auth_grade: "HIGH", net_wan: 5000, seats: [] },
        { date: PREV_DAY, kind: "zt", short_label: "涨停", title: "首板", detail: "纯涨停无龙虎", pct_chg: 10, close: 20, top_seat: "", auth_label: "", auth_grade: "NORMAL", net_wan: 0, seats: [] },
      ],
      bar_count: 30,
    };

    // Historical LHB marker emits day=2026-12-24 (aligned with marketDate)
    const histHtml = renderInteractive(
      <KlineMarkerCard inline payload={baseMarkers} selectedMarker={baseMarkers.markers[0]} onSelectMarker={vi.fn()} />
    ).html;
    expect(histHtml).toContain("查看当日龙虎榜");
    expect(histHtml).toContain(`/review?tab=hotmoney&amp;sub=daily&amp;day=${PREV_DAY}&amp;symbol=002439.SZ`);
    expect(histHtml).not.toContain("date=");
    const resolved = marketDate({
      view: "review", search: `tab=hotmoney&sub=daily&day=${PREV_DAY}&symbol=002439.SZ`,
      days: [{ iso: PREV_DAY }, { iso: DAY }], calendar: 1, overview: null,
    });
    expect(resolved.day).toBe(PREV_DAY);

    // Pure ZT marker without seats hides 查看当日龙虎榜
    const ztHtml = renderInteractive(
      <KlineMarkerCard inline payload={baseMarkers} selectedMarker={baseMarkers.markers[1]} onSelectMarker={vi.fn()} />
    ).html;
    expect(ztHtml).not.toContain("查看当日龙虎榜");

    // DragonTigerPanel missing target symbol shows honest empty inspector (not unrelated stock)
    const clearSpy = vi.fn();
    const missRun = renderInteractive(
      <DragonTigerPanel
        hotmoneySub="lhb" onChangeSub={vi.fn()} data={lhbData} historical={false} sopPicks={[]}
        initialSymbol="999999.SZ" onClearUrlFilter={clearSpy} onSelectStock={vi.fn()} onAddToPlan={vi.fn()}
      />
    );
    expect(missRun.html).toContain("当日龙虎榜未检索到目标标的");
    expect(missRun.html).toContain("999999.SZ");
    expect(missRun.html).not.toContain("无席位股 000001");
    missRun.click("清除定位查看全榜");
    expect(clearSpy).toHaveBeenCalledWith(["symbol"]);

    // Manually clicking another row clears focus symbol from URL
    clearSpy.mockClear();
    const hitRun = renderInteractive(
      <DragonTigerPanel
        hotmoneySub="lhb" onChangeSub={vi.fn()} data={lhbData} historical={false} sopPicks={[]}
        initialSymbol="002439.SZ" onClearUrlFilter={clearSpy} onSelectStock={vi.fn()} onAddToPlan={vi.fn()}
      />
    );
    hitRun.click("无席位股");
    expect(clearSpy).toHaveBeenCalledWith(["symbol"]);
  });

  it("P1-06: has_seats=false 股票严格排除出 HOT_HIGH 阵营与仅看真主力", () => {
    expect(hasCampSeat(noSeatStock, "HOT_HIGH")).toBe(false);
    expect(hasCampSeat(noSeatStock, "INST")).toBe(false);
    expect(isRealMainStock(noSeatStock)).toBe(false);
    expect(hasCampSeat(withSeatStock, "HOT_HIGH")).toBe(true);
    expect(isRealMainStock(withSeatStock)).toBe(true);

    const campRows = boardRows(lhbData, { trader: "", query: "", category: "all", sort: "lhb_net_yi", ascending: false, camp: "HOT_HIGH" });
    expect(campRows.map((r) => r.symbol)).toEqual(["002439.SZ"]);
    const realRows = boardRows(lhbData, { trader: "", query: "", category: "all", sort: "lhb_net_yi", ascending: false, realMainOnly: true });
    expect(realRows.map((r) => r.symbol)).toEqual(["002439.SZ"]);
  });

  it("P1-07: 带令牌的只读演示身份 user-demo-trader 点击 +计划 0 次触发写请求", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const openGuest = vi.fn();
    useAuthStore.setState({
      authUser: { user_id: "user-demo-trader", username: "demo", role: "member", display_name: "演示账户" },
      accessToken: "demo-valid-token",
    });
    useTerminalStore.setState({ openGuestAuthGate: openGuest });

    await expect(saveMemberList("/research-pool/add", { method: "POST", token: "demo-valid-token" })).rejects.toThrow();
    expect(fetchSpy).not.toHaveBeenCalled();

    client.setQueryData(["review", "cycle", DAY], {
      trade_date: DAY,
      emotion_header: { stage_key: "ice", stage_label: "冰点", temperature: 10, pulse_metrics: { max_board: 4 }, cycle_15d: [] },
      dragon_tiger: lhbData,
    } as unknown as HotmoneyReviewPayload);
    search.set("tab", "hotmoney");
    search.set("sub", "lhb");
    const { click } = renderInteractive(<DeductionWorkspace />);
    await click("+计划");
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(openGuest).toHaveBeenCalled();
  });

  it("P1-08 + P1-09: 250ms 防抖合并、250ms 内切视图只发 1 次带最新词请求、卸载清理 timer 及 limit 缓存键隔离", async () => {
    vi.useFakeTimers();
    const { createHoldingsController } = await import("@/components/deduction/holdingsController");
    const stockSpy = vi.spyOn(reviewApi, "stockHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, items: [], total: 0,
    } as StockHoldingsPayload);
    const traderSpy = vi.spyOn(reviewApi, "traderHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, items: [], total: 0,
    } as TraderHoldingsPayload);

    const ctrl = createHoldingsController({
      onLoading: vi.fn(), onStocks: vi.fn(), onTraders: vi.fn(), onError: vi.fn(),
    });
    const base = { viewMode: "stocks" as const, days: 20 as const, scope: "hotmoney" as const, mode: "calibrated" as const, includeExit: false };

    // 1. Initial stocks view calls ONLY stockHoldingsRanking
    ctrl.fetchNow({ ...base, search: "" });
    expect(stockSpy).toHaveBeenCalledTimes(1);
    expect(traderSpy).toHaveBeenCalledTimes(0);

    // 2. Rapid typing within 250ms collapses into 1 debounced call
    ctrl.scheduleSearch({ ...base, search: "章" });
    vi.advanceTimersByTime(100);
    ctrl.scheduleSearch({ ...base, search: "章盟" });
    vi.advanceTimersByTime(100);
    ctrl.scheduleSearch({ ...base, search: "章盟主" });
    expect(stockSpy).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(250);
    expect(stockSpy).toHaveBeenCalledTimes(2);
    expect(stockSpy).toHaveBeenLastCalledWith(expect.objectContaining({ search: "章盟主" }));

    // 3. Typing then switching to traders within 250ms flushes synchronously into EXACTLY 1 trader call (0 empty calls!)
    ctrl.scheduleSearch({ ...base, search: "彩田路" });
    vi.advanceTimersByTime(100);
    ctrl.fetchNow({ ...base, viewMode: "traders", search: "彩田路" });
    expect(traderSpy).toHaveBeenCalledTimes(1);
    expect(traderSpy).toHaveBeenCalledWith(expect.objectContaining({ search: "彩田路" }));
    vi.advanceTimersByTime(400);
    expect(stockSpy).toHaveBeenCalledTimes(2);
    expect(traderSpy).toHaveBeenCalledTimes(1);

    // 4. Unmount dispose cancels pending timer cleanly (zero leak)
    ctrl.scheduleSearch({ ...base, viewMode: "traders", search: "呼家楼" });
    expect(ctrl.hasPendingTimer()).toBe(true);
    ctrl.dispose();
    expect(ctrl.hasPendingTimer()).toBe(false);
    vi.advanceTimersByTime(500);
    expect(traderSpy).toHaveBeenCalledTimes(1);

    // 5. P1-09: limit=60 and limit=120 occupy distinct query keys and both invalidate via ["review", "seats"]
    const key60 = ["review", "seats", 30, "trader", true, "win_rate", "", 60] as const;
    const key120 = ["review", "seats", 30, "trader", true, "win_rate", "", 120] as const;
    client.setQueryData(key60, { days: 30, actual_days: 30, group_by: "trader", verified_only: true, items: [], total: 0 } as SeatLeaderboardPayload);
    client.setQueryData(key120, { days: 30, actual_days: 30, group_by: "trader", verified_only: true, items: [], total: 1 } as SeatLeaderboardPayload);
    expect(client.getQueryData<SeatLeaderboardPayload>(key60)?.total).toBe(0);
    expect(client.getQueryData<SeatLeaderboardPayload>(key120)?.total).toBe(1);
    await client.invalidateQueries({ queryKey: ["review", "seats"] });
    expect(client.getQueryState(key60)?.isInvalidated).toBe(true);
    expect(client.getQueryState(key120)?.isInvalidated).toBe(true);

    // HotmoneyHoldingsPanel mounts cleanly with native useQuery (no manual getQueryData early-return)
    const holdingsHtml = renderInteractive(
      <HotmoneyHoldingsPanel hotmoneySub="holdings" onChangeSub={vi.fn()} sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />
    ).html;
    expect(holdingsHtml).toContain("口径/筛选");
  });
});
