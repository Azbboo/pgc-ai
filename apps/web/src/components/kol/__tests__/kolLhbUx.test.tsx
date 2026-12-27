import fs from "node:fs";
import path from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ReadingPosition } from "@/stores/readingPosition";
import type {
  DragonTigerSeatRow,
  DragonTigerSection,
  DragonTigerStockItem,
  HotmoneyReviewPayload,
  KlineMarkersPayload,
  KolAuthorDetailPayload,
  KolAuthorItem,
  KolHotRankingsPayload,
  RollingDayPulse,
  SeatDossierPayload,
  SeatLeaderboardItem,
  StockHoldingRankItem,
} from "@/types/terminal";
import type { CapitalCampsSection } from "@/types/review";
import { KolLeaderboardPanel } from "../KolLeaderboardPanel";
import { KolHotRankingsPanel } from "../KolHotRankingsPanel";
import { KolAuthorLeaderboard } from "../KolAuthorLeaderboard";
import { StockKolReviewsCard } from "@/components/workstation/StockKolReviewsCard";
import { KlineMarkerCard } from "@/components/workstation/KlineMarkerCard";
import { DragonTigerPanel } from "@/components/deduction/DragonTigerPanel";
import { DragonTigerInspector } from "@/components/deduction/DragonTigerInspector";
import { BriefingCapitalCamps } from "@/components/deduction/briefing/BriefingCapitalCamps";
import { HotmoneyHoldingDetails } from "@/components/deduction/HotmoneyHoldingDetails";
import { SeatLeaderboardPanel } from "@/components/deduction/SeatLeaderboardPanel";
import { SeatLeaderboardDetail } from "@/components/deduction/SeatLeaderboardDetail";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";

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

const instSeat: DragonTigerSeatRow = {
  role_type: "INST", trader_name: "机构专用", seat_name: "机构专用",
  buy_wan: 10300, sell_wan: 2087, net_wan: 8213,
  auth_grade: "HIGH", auth_label: "高可信机构",
  auth_reason: "机构专用单向动用1.03亿（净额+8193万），资金成色较纯。", auth_tone: "optic",
};
const hotSeat: DragonTigerSeatRow = {
  role_type: "HOT", trader_name: "开源西大街", seat_name: "开源证券西安西大街",
  buy_wan: 7478, sell_wan: 38, net_wan: 7440,
  auth_grade: "HIGH", auth_label: "高可信真席",
  auth_reason: "单笔动用7478万达开源西大街常态门槛，无对倒做T痕迹，单向主买可信度高。", auth_tone: "up",
};
const quantSeat: DragonTigerSeatRow = {
  role_type: "QUANT", trader_name: "华鑫上海分公司", seat_name: "华鑫证券上海分公司",
  buy_wan: 3400, sell_wan: 3100, net_wan: 300,
  auth_grade: "MIXED_QUANT", auth_label: "混居量化",
  auth_reason: "高频混居营业部，次日早盘易高开砸盘。", auth_tone: "gold",
};
const lasaSeat: DragonTigerSeatRow = {
  role_type: "LASA", trader_name: "拉萨团结路", seat_name: "东方财富拉萨团结路",
  buy_wan: 1200, sell_wan: 300, net_wan: 900,
  auth_grade: "LASA", auth_label: "拉萨散户席", auth_reason: "拉萨散户席位接盘。", auth_tone: "down",
};

const realStock: DragonTigerStockItem = {
  symbol: "002439.SZ", code: "002439", name: "启明星辰", industry: "软件服务",
  close: 21.5, pct_chg: 9.98, turnover_rate: 18.5, amount_yi: 18.2,
  lhb_buy_yi: 3.46, lhb_sell_yi: 1.46, lhb_net_yi: 2.0, lhb_amount_yi: 4.92, lhb_ratio_pct: 27.0,
  reason: "涨幅偏离", has_seats: true, category: "inst", structure_tag: "真机构+游资共振",
  structure_tone: "up", verdict: "机构与高可信游资共振主攻", hot_money_tags: ["真·开源西大街 +7440万"],
  inst_net_wan: 8213, lasa_buy_wan: 0, lasa_seat_count: 0, high_conf_hot_count: 1,
  suspect_seat_count: 0, quant_seat_count: 0, spoof_warning: "",
  buy_seats: [instSeat, hotSeat], sell_seats: [instSeat],
};
const quantStock: DragonTigerStockItem = {
  ...realStock, symbol: "002104.SZ", code: "002104", name: "恒宝股份", industry: "通信设备",
  lhb_net_yi: 0.2, category: "mixed", structure_tag: "量化/混居主导防砸", structure_tone: "gold",
  verdict: "量化席位主导，防次日砸盘", hot_money_tags: ["混居/量化 +3400万"],
  inst_net_wan: 0, high_conf_hot_count: 0, quant_seat_count: 2, buy_seats: [quantSeat], sell_seats: [],
};
const lasaStock: DragonTigerStockItem = {
  ...realStock, symbol: "301513.SZ", code: "301513", name: "散户接盘股", lhb_net_yi: -0.15,
  category: "lasa", structure_tag: "拉萨天团接盘警惕", structure_tone: "down",
  verdict: "拉萨散户接盘", hot_money_tags: [], inst_net_wan: 0, lasa_buy_wan: 2400,
  lasa_seat_count: 2, high_conf_hot_count: 0, buy_seats: [lasaSeat], sell_seats: [],
};

const lhbData: DragonTigerSection = {
  data_date: DAY, has_seat_detail: true, listed_stocks: [realStock, quantStock, lasaStock],
  summary_stats: {
    total_stocks: 57, hotmoney_buy_stocks: 11, inst_buy_stocks: 3, lasa_warn_stocks: 8,
    suspect_warn_stocks: 3, active_traders_count: 1, high_conf_traders_count: 5,
  },
  active_traders: [{
    name: "开源西大街", style_note: "主线连板", buy_wan: 7478, sell_wan: 38, net_buy_wan: 7440,
    action_tag: "主买进攻", auth_grade: "HIGH", auth_label: "高可信真席", high_conf_count: 1, suspect_count: 0,
    stocks: [{
      symbol: realStock.symbol, code: realStock.code, name: realStock.name, pct_chg: realStock.pct_chg,
      buy_wan: 7478, sell_wan: 38, net_wan: 7440, side_label: "主买",
      auth_grade: "HIGH", auth_label: "高可信真席", auth_reason: hotSeat.auth_reason,
    }],
  }],
};

const capitalCamps: CapitalCampsSection = {
  data_date: DAY, has_lhb_data: true, has_etf_flow: false,
  dominant_style: "机构游资共振", dominant_summary: "真机构与游资合力进攻",
  camps: [
    { camp_key: "INST", camp_label: "真机构", tone: "optic", buy_yi: 6.68, sell_yi: 14.5, net_yi: -7.82, stock_count: 27, top_themes: ["软件服务"], top_stocks: [], note: "真机构" },
    { camp_key: "NORTH", camp_label: "北向通道", tone: "purple", buy_yi: 0.69, sell_yi: 0.78, net_yi: -0.09, stock_count: 3, top_themes: ["软件服务"], top_stocks: [], note: "北向" },
    { camp_key: "HOT_HIGH", camp_label: "高可信游资", tone: "up", buy_yi: 5.59, sell_yi: 2.82, net_yi: 2.77, stock_count: 15, top_themes: ["软件服务"], top_stocks: [], note: "游资" },
    { camp_key: "QUANT", camp_label: "量化·假机构", tone: "gold", buy_yi: 60.61, sell_yi: 65.14, net_yi: -4.53, stock_count: 43, top_themes: ["通信设备"], top_stocks: [], note: "量化" },
    { camp_key: "LASA", camp_label: "拉萨散户", tone: "down", buy_yi: 7.0, sell_yi: 5.65, net_yi: 1.35, stock_count: 25, top_themes: ["软件服务"], top_stocks: [], note: "拉萨" },
  ],
  multi_day_accumulations: [
    { symbol: "002439.SZ", code: "002439", name: "启明星辰", industry: "软件服务", close: 21.5, pct_chg: 9.98, days_count: 2, camp_tags: ["真机构"], cum_net_yi: 1.06, today_net_yi: 0.82, evidence: "近3日2天净买" },
  ],
  resonance_locks: [
    { symbol: "002439.SZ", code: "002439", name: "启明星辰", industry: "软件服务", close: 21.5, pct_chg: 9.98, inst_net_yi: 0.82, hot_net_yi: 0.74, hot_traders: ["开源西大街"], evidence: "机构与游资同日共振" },
  ],
  sector_money_resonance: [], capital_traps: [],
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
    rollingDays: [{ iso: DAY, ceil: 4 } as RollingDayPulse], dayIdx: 0,
  });
});

afterEach(() => {
  client.clear();
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function renderHtml(ui: React.ReactNode): string {
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
  return html;
}

describe("PGC-S65 Phase 2 · KOL 与游资龙虎榜 UX 精修回归套件", () => {
  it("1. KOL 单行工作条压缩头部、透传 onAskStock、移除冗余看盘并补齐问参谋/+计划/推演与移动分段", () => {
    const rankingsPayload: KolHotRankingsPayload = {
      days: 3, anchor_date: DAY, since_date: "2026-12-23", hide_high_risk: false,
      total_reviews: 12, total_stocks: 1, total_directions: 1,
      directions: [{
        rank: 1, direction_name: "数据安全", direction_source: "主线板块", sector_gain_pct: 4.5,
        consensus_score: 120.5, mention_count: 12, unique_authors: 6, sa_author_count: 4, stock_count: 1,
        stance_counts: { BULL: 8, PULLBACK: 2, DIVERGE: 2, BEAR: 0 }, risk_flags: [], is_high_risk: false,
        leading_stocks: [{ symbol: "002439.SZ", stock_name: "启明星辰", pct_chg: 9.98, consensus_score: 98, unique_authors: 6 }],
        stock_symbols: ["002439.SZ"],
      }],
      stocks: [{
        rank: 1, symbol: "002439.SZ", stock_name: "启明星辰", primary_direction: "数据安全",
        directions: ["数据安全"], direction_source: "主线板块", latest_close: 21.5, pct_chg: 9.98,
        consec_boards: 2, consensus_score: 98.4, mention_count: 12, unique_authors: 6, sa_author_count: 4,
        stance_counts: { BULL: 8, PULLBACK: 2, DIVERGE: 2, BEAR: 0 }, net_bull_count: 8,
        risk_flags: [], is_high_risk: false,
        top_authors: [{ author_id: "kol-1", author_name: "龙头猎手", tier: "S", school_tag: "连板派", reliability_tag: "实盘强手", stance: "BULL" }],
        latest_published_at: `${DAY} 19:20`, reviews: [],
      }],
    };
    client.setQueryData(["intel", "kol", "u-tester", "rankings", 3, false], rankingsPayload);

    const onAskStock = vi.fn();
    const html = renderHtml(<KolLeaderboardPanel onAskStock={onAskStock} />);
    expect(html).toContain('aria-label="选手热议子视图"');
    expect(html).not.toContain('role="tablist"');
    expect(html).toContain('aria-label="热议榜单切换"');
    expect(html).toContain("热议方向");
    expect(html).toContain("热议个股");
    expect(html).toContain("问参谋");
    expect(html).toContain("+计划");
    expect(html).toContain("推演");
    expect(html).not.toMatch(/>看盘<\/button>/);

    const hotPanelHtml = renderHtml(
      <KolHotRankingsPanel onInspectAuthor={vi.fn()} onAskStock={onAskStock} />
    );
    expect(hotPanelHtml).toContain("问参谋");
  });

  it("2. 博主胜率榜展示 3日均益(t3_avg_pct)、默认验真≥5次过滤并消费 view/author URL 参数", () => {
    const authors: KolAuthorItem[] = [
      {
        author_id: "kol-high", display_name: "实盘老手", tier: "S", school_tag: "趋势龙头",
        platform_handles: {}, bio: "稳健跟踪", is_active: true, created_at: DAY, updated_at: DAY, review_count: 12,
        scorecard: { t1_win_rate: 78.5, t1_avg_pct: 3.42, t3_avg_pct: 6.88, noodle_rate: 8.3, verified_calls: 10, total_calls: 12, reliability_tag: "实盘强手" },
      },
      {
        author_id: "kol-low", display_name: "低样本新人", tier: "A", school_tag: "打板",
        platform_handles: {}, bio: "样本较少", is_active: true, created_at: DAY, updated_at: DAY, review_count: 2,
        scorecard: { t1_win_rate: 100, t1_avg_pct: 9.5, t3_avg_pct: 12.0, noodle_rate: 0, verified_calls: 2, total_calls: 2, reliability_tag: "样本积累中" },
      },
    ];
    const detail: KolAuthorDetailPayload = { author: authors[0], scorecard: authors[0].scorecard, recent_reviews: [] };
    client.setQueryData(["intel", "kol", "u-tester", "authors"], { authors, total: 2 });
    client.setQueryData(["intel", "kol", "u-tester", "author", "kol-high"], detail);

    const boardHtml = renderHtml(
      <KolAuthorLeaderboard subMode="leaderboard" onChangeSub={vi.fn()} initialId="" inspectStock={vi.fn()} onAskStock={vi.fn()} />
    );
    expect(boardHtml).toContain("3日均益");
    expect(boardHtml).toContain("+6.88%");
    expect(boardHtml).toContain("仅看验真 ≥ 5 次");
    expect(boardHtml).toContain("实盘老手");
    expect(boardHtml).not.toContain("低样本新人");

    search.set("view", "leaderboard");
    search.set("author", "低样本新人");
    const linkedHtml = renderHtml(<KolLeaderboardPanel onAskStock={vi.fn()} />);
    expect(linkedHtml).toContain("定位：低样本新人");
    expect(linkedHtml).toContain("低样本新人");
  });

  it("3. 当日龙虎榜支持量化/混居分类、仅看真主力开关、计数与行数一致、五大阵营深链与微标", () => {
    const html = renderHtml(
      <DragonTigerPanel
        hotmoneySub="lhb" onChangeSub={vi.fn()} data={lhbData} capitalCamps={capitalCamps}
        historical={false} sopPicks={[]} initialCamp="INST" initialFlag="resonance"
        initialSymbol="002439.SZ" onClearUrlFilter={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()}
      />
    );
    expect(html).toContain("量化/混居");
    expect(html).toContain("仅看真主力");
    expect(html).toMatch(/全部 <span[^>]*>3<\/span>/);
    expect(html).toContain("阵营：真机构");
    expect(html).toContain("标记：共振锁仓");
    expect(html).toContain("定位：002439.SZ");
    expect(html).toContain("3日连加");
    expect(html).toContain("共振锁仓");
    expect(html).toContain("启明星辰");
    expect(html).not.toContain("恒宝股份");
    expect(html).not.toContain("散户接盘股");
    expect(html).not.toContain("5/1");

    const campHtml = renderHtml(
      <BriefingCapitalCamps
        data={capitalCamps} day={DAY} historical={false}
        actions={{ selected: new Set(), tactical: { onTactical: undefined, pendingSymbol: undefined }, onSelect: vi.fn(), hidden: false, avoid: new Set(), add: vi.fn() }}
      />
    );
    expect(campHtml).toContain("/review?tab=hotmoney&amp;sub=daily&amp;camp=INST");
    expect(campHtml).toContain("/review?tab=hotmoney&amp;sub=daily&amp;camp=QUANT");
    expect(campHtml).toContain("/review?tab=hotmoney&amp;sub=daily&amp;flag=three_day_add");
    expect(campHtml).toContain("/review?tab=hotmoney&amp;sub=daily&amp;flag=resonance");
  });

  it("4. 龙虎榜详情去重机构专用、修正卖侧文案、验真理由使用 line-clamp-2、动态窗口天数", () => {
    const html = renderHtml(
      <DragonTigerInspector
        stock={realStock} inPlan={false} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} openSeatDossier={vi.fn()}
      />
    );
    expect(html).not.toContain("机构专用 · 机构专用");
    expect(html).toContain("line-clamp-2");
    const sellSection = html.split("卖出前五")[1] ?? "";
    expect(sellSection).not.toContain("单向动用");
    expect(sellSection).toContain("卖侧卖出");

    const seatModalSrc = fs.readFileSync(path.resolve(__dirname, "../../modals/SeatDossierModal.tsx"), "utf-8");
    expect(seatModalSrc).toContain("近 ${windowDays} 个交易日");
    expect(seatModalSrc).not.toContain("近 12 个交易日");
  });

  it("5. 游资持仓榜内联30日胜率+战术推演、席位榜合并工作条并补+计划/推演、双工作站小卡闭环", () => {
    const winrates = new Map<string, SeatLeaderboardItem>([[
      "彩田路", {
        key: "彩田路", display_name: "彩田路", role_type: "HOT", tier: "S", style_tag: "核心主攻",
        branches: [], appearances: 16, buy_count: 16, verified_buy_count: 16, total_buy_yi: 12.64, total_net_yi: 9.2,
        avg_buy_wan: 7900, t1_open_avg_pct: 2.1, t1_close_avg_pct: 3.95, t1_win_rate: 81.2, t3_close_avg_pct: 8.99,
        noodle_rate: 6.2, tracked_calls: 16, top_industries: [], latest_trade_date: DAY, latest_stock: "东信和平", latest_symbol: "002017.SZ",
      },
    ]]);
    const stockHolding: StockHoldingRankItem = {
      symbol: "002017.SZ", stock_name: "东信和平", industry: "通信设备", latest_close: 21.0, latest_pct_chg: 0.57,
      holder_count: 1, active_holder_count: 1, watch_holder_count: 0, suspected_exit_count: 0,
      est_holding_yi: 1.56, est_holding_wan: 15600, active_holding_yi: 1.56, latest_buy_date: "2026-12-23",
      total_buy_yi: 2.0, total_sell_yi: 0.44, weighted_unrealized_pct: 3.65,
      overall_status: "ACTIVE", overall_status_label: "高置信在场",
      holders: [{
        holder_key: "彩田路", holder_name: "彩田路", tier: "S", role_type: "HOT",
        symbol: "002017.SZ", stock_name: "东信和平", industry: "通信设备",
        status: "ACTIVE", status_label: "高置信在场",
        est_holding_yi: 1.56, unrealized_pct: 3.65, first_buy_date: "2026-12-18", last_buy_date: "2026-12-23",
        total_buy_yi: 2.0, total_sell_yi: 0.44, exit_reason: "未见大额卖出",
      } as StockHoldingRankItem["holders"][number]],
    };
    const holdingHtml = renderHtml(
      <HotmoneyHoldingDetails
        viewMode="stocks" activeStock={stockHolding} activeTrader={null}
        stocksQueue={{ title: "持仓", items: [] }} traderPositionsQueue={{ title: "持仓", items: [] }}
        traderWinrates={winrates} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onTactical={vi.fn()} sopPicks={[]}
      />
    );
    expect(holdingHtml).toContain("30日胜率");
    expect(holdingHtml).toContain("81%");
    expect(holdingHtml).toContain("+3.95%");
    expect(holdingHtml).toContain("战术推演");

    const seatPanelHtml = renderHtml(
      <SeatLeaderboardPanel hotmoneySub="seats" onChangeSub={vi.fn()} onSelectStock={vi.fn()} />
    );
    expect(seatPanelHtml).toMatch(/<nav .*aria-label="游资龙虎榜视图".*10日.*30日.*60日.*游资归并.*单营业部.*仅真席.*<\/nav>/);

    const dossier: SeatDossierPayload = {
      trader_name: "彩田路", trade_date: DAY, profile_hint: "一线游资", style_tag: "趋势主攻", style_tone: "up",
      style_verdict: "次日溢价强劲", shared_branch_risk: false, scan_days: 30,
      stats: {
        total_appearances: 16, buy_appearances: 16, high_conf_count: 14, high_conf_ratio_pct: 90,
        avg_buy_wan: 7900, total_net_yi: 9.2, tracked_next_count: 16, next_open_avg_pct: 2.1,
        next_close_avg_pct: 3.95, t3_close_avg_pct: 8.99, next_win_rate_pct: 81, noodle_rate_pct: 6,
      },
      preferred_industries: [],
      recent_trades: [{
        trade_date: DAY, symbol: "002017.SZ", code: "002017", name: "东信和平", industry: "通信设备",
        seat_name: "深圳彩田路", side: "BUY", buy_wan: 8000, sell_wan: 0, net_wan: 8000,
        auth_grade: "HIGH", auth_label: "高可信真席", auth_reason: "常态体量主买", event_pct_chg: 9.98,
        next_open_pct: 2.0, next_close_pct: 4.5, t3_close_pct: 9.2, next_verdict: "强势延续",
      }],
    };
    client.setQueryData(["review", "seat", "彩田路", 30, true], dossier);
    const seatDetailHtml = renderHtml(
      <SeatLeaderboardDetail
        selectedKey="彩田路" days={30} verifiedOnly sopPicks={[]}
        inspectStock={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onTactical={vi.fn()}
      />
    );
    expect(seatDetailHtml).toContain("+计划");
    expect(seatDetailHtml).toContain("推演");

    search.set("tab", "hotmoney");
    search.set("sub", "daily");
    client.setQueryData(["review", "cycle", DAY], {
      trade_date: DAY,
      emotion_header: { stage_key: "freeze", stage_label: "冰点", temperature: 10, pulse_metrics: { max_board: 4 }, cycle_15d: [] },
      dragon_tiger: lhbData, capital_camps: capitalCamps,
    } as unknown as HotmoneyReviewPayload);
    expect(renderHtml(<DeductionWorkspace />)).toContain("lg:hidden");

    const markerPayload: KlineMarkersPayload = {
      symbol: "002439.SZ", name: "启明星辰", board_limit_pct: 10,
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "真机构+游资" },
      markers: [{
        date: DAY, kind: "lhb_buy", short_label: "龙虎买", title: "真机构+游资共振", detail: "买五净流入2亿",
        pct_chg: 9.98, close: 21.5, top_seat: "开源西大街", auth_label: "高可信真席", auth_grade: "HIGH", net_wan: 7440, seats: [],
      }],
      bar_count: 60,
    };
    const klineHtml = renderHtml(
      <KlineMarkerCard inline payload={markerPayload} selectedMarker={markerPayload.markers[0]} onSelectMarker={vi.fn()} />
    );
    expect(klineHtml).toContain("查看当日龙虎榜");
    expect(klineHtml).toContain("/review?tab=hotmoney&amp;sub=daily&amp;date=2026-12-25&amp;symbol=002439.SZ");
    expect(klineHtml).toContain("+计划");

    const stockCardHtml = renderHtml(<StockKolReviewsCard symbol="002439.SZ" stockName="启明星辰" />);
    expect(stockCardHtml).toContain("/agent?tab=kol&amp;view=leaderboard&amp;sub=leaderboard&amp;symbol=002439.SZ");
    const stockCardSrc = fs.readFileSync(path.resolve(__dirname, "../../workstation/StockKolReviewsCard.tsx"), "utf-8");
    expect(stockCardSrc).toContain("/agent?tab=kol&view=leaderboard&author=");
  });

  it("6. HotmoneyHoldingsPanel 使用 250ms 防抖与按 viewMode 单接口按需请求，且无原生对话框或 select", () => {
    const src = fs.readFileSync(path.resolve(__dirname, "../../deduction/HotmoneyHoldingsPanel.tsx"), "utf-8");
    expect(src).toContain("250");
    expect(src).toContain("clearTimeout");
    expect(src).toContain('viewMode === "stocks"');
    expect(src).not.toContain("Promise.all");
    expect(src).not.toContain("<select");
  });
});
