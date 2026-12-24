import React, { type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readScreen } from "@/components/theme/discoveryRoute";
import { arenaQuery, timelineQuery } from "@/lib/screenerQueries";
import { strategyTimeline } from "@/lib/timelineApi";
import type {
  StrategyArenaPayload, StrategyArenaPickItem, StrategyTimelineItem, StrategyTimelineResponse, TimelineSegment, TimelineSort,
} from "@/types/terminal";
import { FadedSignalsSection } from "../FadedSignalsSection";
import { IntradayTimelineRow, signalTag } from "../IntradayTimelineRow";
import { IntradayTimelineView, TimelineToolbar } from "../IntradayTimelineView";
import { effectiveDisplayMode, ScreenerModeBar, type RadarDisplayMode } from "../ScreenerModeBar";
import { StockScreenerWorkspace } from "../StockScreenerWorkspace";
import { defaultFilters } from "../useIntradayTimeline";

let params = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useSearchParams: () => params,
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/screener",
}));

const day = "2026-12-10";
const item: StrategyTimelineItem = {
  trade_date: day, symbol: "600100.SH", name: "样本甲", code: "600100", industry: "机械",
  strategy_id: "vol_breakout", strategy_track: "short", first_grade: "A", first_score: 84,
  first_signal_tag: "放量突破", first_reason: "量价齐升", segment_key: "MORNING_EARLY",
  first_seen_at: "09:42", first_price: 18.4, first_pct_chg: 4.12, latest_price: 19.48,
  latest_pct_chg: 10, after_trigger_pct: 5.87, max_gain_after_pct: 6.42,
  peak_at: "", peak_price_after: 19.58, trough_at: "10:28", trough_price_after: 18.24,
  max_drawdown_after_pct: -0.85, last_seen_at: "11:00", last_active_at: "11:00",
  status: "ACTIVE", hit_count: 3, reentry_count: 1, streak_count: 2, exited_at: "", max_score: 86,
  close_price: null, close_pct_chg: null, close_after_trigger_pct: null,
  t1_close_price: null, t1_after_trigger_pct: null, updated_at: "11:00",
  events: [
    { at: "09:42", type: "FIRST_HIT", price: 18.4, pct_chg: 4.12 },
    { at: "10:00", type: "FADED", price: 18.5, pct_chg: 4.68 },
    { at: "10:13", type: "REENTRY", price: 18.6, pct_chg: 5.25 },
  ],
  strategy_trail: ["温和放量", "首板精选", "主线龙头", "竞价猎手"].map((short_name, i) => ({
    strategy_id: ["vol_breakout", "first_board", "mainline_leader_dip", "auction_hunter"][i],
    short_name, first_seen_at: ["09:42", "09:52", "10:00", "10:05"][i],
    first_price: 18.4, first_pct_chg: 4.12, status: "ACTIVE", score: 84,
  })),
};

const segments: TimelineSegment[] = [
  { key: "AUCTION_0925", label: "09:25 竞价定格", count: 1 },
  { key: "MORNING_EARLY", label: "09:30–10:30 早盘主攻", count: 1 },
  { key: "MORNING_LATE", label: "10:30–11:30 午盘前", count: 1 },
  { key: "AFTERNOON_MAIN", label: "13:00–14:30 午后异动", count: 1 },
  { key: "TAIL_CLOSE", label: "14:30–15:00 尾盘博弈", count: 1 },
];
const payload: StrategyTimelineResponse = {
  trade_date: day, strategy_id: "opportunities", has_timeline_data: true, empty_reason: "",
  updated_at: "14:55", sector_scope: null, segments,
  summary: {
    total_count: 5, active_count: 2, faded_count: 2, limit_up_count: 1, flash_count: 1,
    positive_after_count: 3, avg_after_pct: -0.13, win_rate_after_pct: 60, avg_peak_pct: 3.4, limit_up_rate_pct: 20,
  },
  items: segments.map(({ key }, i) => ({
    ...item, symbol: `60010${i}.SH`, name: "标的" + i, first_seen_at: ["09:25", "09:42", "10:33", "13:11", "14:32"][i],
    segment_key: key,
  })),
};
const faded: StrategyTimelineItem = {
  ...item, name: "样本乙", symbol: "600101.SH", code: "600101", status: "FADED", hit_count: 1, reentry_count: 0, exited_at: "13:27",
};
const pick: StrategyArenaPickItem = {
  symbol: item.symbol, code: item.code, name: item.name, price: 19.48, pct_chg: 10, amount_yi: 3,
  sector_zt_count: 3, grade: "A", score: 84, quadrant: { sweet: false, x: 1, y: 2, size: 8 }, signal_tag: "突破",
  industry: item.industry, rank_idx: 1, emotion_stage: "start", emotion_temp: 55, reason_brief: "放量", factors: {},
  levels: { strike_low: 18, strike_high: 20, stop_price: 17, target_price: 21, rr_ratio: 1, ma5: 18, ma10: 17 },
  intraday_trace: { ...item, status: "LIMIT_UP", peak_at: "10:18", after_trigger_pct: 3.2 },
};
const arena: StrategyArenaPayload = {
  trade_date: day, total_scanned: 5000, history_days: 12, pending_proposals: 0, active_params: {},
  strategies: [{
    strategy_id: "vol_breakout", name: "温和放量", short_name: "温和放量", tagline: "放量突破",
    version_id: "1", version_tag: "初始", suitability: "适度参与", suit_tone: "optic", win_rate: 60,
    meat_rate: 20, avg_close_pct: 2, big_noodle_rate: 10, portfolio_return_pct: 1, verified_picks: 5,
    stage_win_rate: 60, stage_avg_pct: 3,
  }],
  selected_strategy: {
    strategy_id: "opportunities", name: "全部机会", short_name: "全部机会", best_stages: [], tagline: "全部",
    quadrant: { x_label: "涨幅", y_label: "策略分", sweet_x: [1, 2], sweet_y: [80, 90], sweet_label: "甜区" },
  },
  emotion: { temp: 55, stage_key: "start", stage_label: "启动", stage_blocked: false, today_banner: "", position_cap_pct: 30 },
  items: [pick], intraday_faded_items: [faded],
  intraday_timeline_meta: { has_data: true, total_triggered: 5, active_count: 2, limit_up_count: 1, faded_count: 2, updated_at: "14:55" },
};
const actions = {
  analyzing: false, inPoolSet: new Set<string>(), onSelectStock: vi.fn(), onAddBattlePlan: vi.fn(),
};
const controls = {
  historical: true, onScene: vi.fn(), strategies: arena.strategies, selectionId: "opportunities" as const,
  navCollapsed: false, onExpandNav: vi.fn(), onOpenMobileNav: vi.fn(),
};
const view = (data: StrategyTimelineResponse = payload, sortBy: TimelineSort = "latest_first", historical = true) => (
  <IntradayTimelineView {...controls} historical={historical} actions={actions} onTable={vi.fn()}
    timeline={{
      payload: data, filters: { ...defaultFilters, sortBy }, setFilters: vi.fn(),
      error: false, fetching: false, changing: false, refetchTimeline: vi.fn(),
    }} />
);
function screen(search: string, items = arena.items) {
  params = new URLSearchParams(search);
  const { day, selectionId } = readScreen(params, false);
  const client = new QueryClient();
  client.setQueryData(arenaQuery(selectionId, null, day, "").queryKey, { ...arena, items });
  client.setQueryData(timelineQuery({
    strategy_id: selectionId, trade_date: day || undefined, status: "ALL", hide_flash: false, sort_by: "latest_first",
  }).queryKey, payload);
  const html = render(<QueryClientProvider client={client}><StockScreenerWorkspace /></QueryClientProvider>);
  client.clear();
  return html;
}

// Walk the actual button and compact picker props under the repository's Node renderer.
type NodeProps = {
  children?: ReactNode; "aria-label"?: string; "aria-expanded"?: boolean;
  onClick?: () => void; onChange?: (value: string) => void; options?: [string, string][]; variant?: string;
};
function nodes(node: ReactNode): ReactElement<NodeProps>[] {
  return React.Children.toArray(node).flatMap((child): ReactElement<NodeProps>[] =>
    React.isValidElement<NodeProps>(child) ? [child, ...nodes(child.props.children)] : []
  );
}
const text = (html: string) => html.replace(/<[^>]+>/g, "");
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-10T11:05:00+08:00"));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("盘中时间轴路由及查询", () => {
  it("默认图表，早盘的显式时间轴链接也直达雷达，历史日只保留明细表和时间轴", () => {
    expect(readScreen(new URLSearchParams(), false).displayMode).toBe("split");
    expect(readScreen(new URLSearchParams("display=timeline"), true)).toMatchObject({ mode: "radar", displayMode: "timeline" });
    expect(effectiveDisplayMode("split", false, true)).toBe("table");
    expect(effectiveDisplayMode("chart", true, false)).toBe("table");
    expect(effectiveDisplayMode("timeline", true, true)).toBe("timeline");
    const html = screen("day=" + day);
    expect(html).toContain("明细表");
    expect(html).toContain("时间轴");
    expect(html).not.toMatch(/图\+表|象限图|首触 09:42|含今日已退出/);
    expect(screen("day=" + day + "&display=timeline")).toContain("全天兑现摘要");
  });

  it.each(["split", "table"] as const)("可从 %s 切到时间轴再切回，徽标取全天总数", (start) => {
    const change = vi.fn();
    function Modes({ displayMode, target }: { displayMode: RadarDisplayMode; target: string }) {
      const tree = ScreenerModeBar({
        mode: "radar", historical: false, dayControl: null, displayMode, arena, loading: false, refreshing: false,
        poolCollapsed: true, poolCount: 0, handleModeChange: vi.fn(), setDisplayMode: change,
        onTogglePool: vi.fn(), onRefresh: vi.fn(),
      });
      nodes(tree).find((n) => n.type === "button" && React.Children.toArray(n.props.children).includes(target))!.props.onClick!();
      return tree;
    }
    const html = render(<Modes displayMode={start} target="时间轴" />);
    expect(text(html)).toContain("时间轴5");
    render(<Modes displayMode="timeline" target={start === "split" ? "图+表" : "明细表"} />);
    expect(change.mock.calls).toEqual([["timeline"], [start]]);
  });

  it("只读请求传递七个参数，日期、状态和排序隔离缓存，并拒绝错日响应", async () => {
    const fetch = vi.fn(async () => Response.json(payload));
    vi.stubGlobal("fetch", fetch);
    const args = {
      trade_date: day, strategy_id: "opportunities", sector_level: "CONCEPT", sector_code: "人工智能&芯片",
      status: "LIMIT_UP", hide_flash: true, sort_by: "after_pct",
    } as const;
    await strategyTimeline(args);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.method ?? "GET").toBe("GET");
    expect(new URL(url).pathname).toBe("/api/v1/strategy/timeline");
    expect(Object.fromEntries(new URL(url).searchParams)).toEqual({ ...args, hide_flash: "true" });
    const query = timelineQuery(args);
    expect(query).toMatchObject({ staleTime: 20_000, retry: false });
    expect(query.queryKey).not.toEqual(timelineQuery({ ...args, status: "ALL" }).queryKey);
    expect(query.queryKey).not.toEqual(timelineQuery({ ...args, sort_by: "peak_pct" }).queryKey);
    await expect(new QueryClient().fetchQuery(timelineQuery({ trade_date: "2026-12-09" }))).rejects.toThrow("交易日");
  });
});

describe("全天兑现与轨迹", () => {
  it("摘要使用全量统计，筛选无结果和启用前无记录分别提示；当日盘前给出捕获时间", () => {
    const empty = { ...payload, items: [] };
    const filtered = text(render(view(empty)));
    for (const label of ["5 只", "在榜 2 · 封板 1 · 退出 2", "60.00%", "3/5 只上涨", "-0.13%", "+3.40%", "20.00%", "当前筛选条件下暂无符合的盘中信号", "重置筛选"]) {
      expect(filtered).toContain(label);
    }
    const missing = { ...empty, has_timeline_data: false, empty_reason: "启用前只有收盘快照" };
    const archived = render(view(missing));
    expect(archived).toContain(missing.empty_reason);
    expect(archived).toContain("切回明细表");
    expect(archived).not.toContain("重置筛选");
    vi.setSystemTime(new Date("2026-12-10T09:21:00+08:00"));
    expect(render(view(missing, "latest_first", false))).toContain("09:25 捕获窗口");
  });

  it("状态、隐藏闪现、排序及历史策略选择均提交正确参数", () => {
    const onFilter = vi.fn();
    const tree = TimelineToolbar({ ...controls, summary: payload.summary, filters: defaultFilters, onFilter });
    const children = nodes(tree);
    children.filter((n) => n.type === "button").forEach((n) => n.props.onClick!());
    const picker = (label: string) => children.find((n) => n.props["aria-label"] === label)!.props;
    const sorter = picker("时间轴排序");
    const scene = picker("时间轴策略");
    expect([sorter.variant, scene.variant]).toEqual(["compact", "compact"]);
    expect(scene.options?.map(([id]) => id)).toEqual(["opportunities", "resonance", "vol_breakout"]);
    expect(sorter.options?.map(([id]) => id)).toEqual(["latest_first", "earliest_first", "after_pct", "peak_pct"]);
    sorter.onChange!("peak_pct");
    scene.onChange!("vol_breakout");
    expect(controls.onScene).toHaveBeenCalledWith("vol_breakout");
    expect(onFilter.mock.calls.map(([f]) => f)).toEqual([
      ...["ALL", "ACTIVE", "LIMIT_UP", "FADED"].map((status) => ({ ...defaultFilters, status })),
      { ...defaultFilters, hideFlash: true }, { ...defaultFilters, sortBy: "peak_pct" },
    ]);
    expect(render(tree)).toMatch(/aria-pressed="false" title="仅看持续确认（≥3 次）、已封板或竞价信号"/);
  });

  it.each(["latest_first", "earliest_first"] as const)("%s 五时段正倒序，空段省略，组内保留返回顺序", (sort) => {
    const extra = { ...item, name: "同段在先", symbol: "600888.SH" };
    const html = render(view({ ...payload, items: [extra, ...payload.items] }, sort));
    const labels = segments.map((s) => s.label);
    if (sort === "latest_first") labels.reverse();
    const headings = [...html.matchAll(/<h3[^>]*>(.*?)<\/h3>/g)].map((m) => text(m[1]).replace(/\d+ 只$/, ""));
    expect(headings).toEqual(labels);
    expect(html.indexOf("同段在先")).toBeLessThan(html.indexOf("标的1"));
    expect(render(view({ ...payload, items: [item] }, sort))).not.toContain("尾盘博弈");
  });
  it.each(["after_pct", "peak_pct"] as const)("%s 按收益返回顺序展示，不重分时段", (sort) => {
    const html = render(view({ ...payload, items: [payload.items[3], payload.items[1]] }, sort));
    expect(html).not.toContain("<h3");
    expect(html.indexOf("标的3")).toBeLessThan(html.indexOf("标的1"));
    expect(text(html)).toContain("13:11午后异动");
  });

  it("聚合策略链只亮出前三个，保留全部标题和状态变化，峰值空时刻不推测", () => {
    const html = render(<IntradayTimelineRow item={item} actions={actions} aggregate closed={false} />);
    expect(html).toContain("09:42 温和放量 → 09:52 首板精选 → 10:00 主线龙头 → 10:05 竞价猎手");
    expect(text(html)).toContain("主线龙头+1");
    expect(text(html)).not.toContain("竞价猎手");
    expect(text(html)).toContain("二次重入");
    expect(html).toContain("10:13 重入 ¥18.60");
    expect(text(html)).toContain("最高 +6.42%回撤 -0.85% 10:28");
    expect(text(html)).toContain("现价 ¥19.48触发后 +5.87%");
    expect(html).toContain("data-preview-target");
    const single = text(render(<IntradayTimelineRow item={item} actions={actions} aggregate={false} closed={false} />));
    expect(single).toContain("放量突破 84分");
    expect(single).not.toContain("首板精选");
  });

  it("历史和收盘定格独立引用收盘收益，次日为零也展示，非有限值不污染界面", () => {
    const settled = { ...item, close_price: 18.77, close_after_trigger_pct: 2.01, t1_after_trigger_pct: 0 };
    const html = render(view({ ...payload, items: [settled] }));
    expect(text(html)).toContain("收盘 ¥18.77触发至收盘 +2.01%次日 0.00%");
    expect(html).not.toContain("入待买");
    expect(html).toContain('data-preview-day="' + day + '"');
    const bad = { ...settled, first_price: Infinity, max_gain_after_pct: NaN, t1_after_trigger_pct: null };
    const row = render(<IntradayTimelineRow item={bad} actions={actions} aggregate closed />);
    expect(text(row)).toContain("收盘 ¥18.77触发至收盘 +2.01%");
    expect(row).not.toMatch(/NaN|undefined|Infinity|次日/);
  });

  it("新入待买传真实策略和最多 32 个字符的来源，已有预案不可重复入池", () => {
    const long = { ...item, strategy_trail: [{ ...item.strategy_trail[0], short_name: "温和放量🚀".repeat(15) }] };
    const tag = signalTag(long);
    expect(Array.from(tag)).toHaveLength(32);
    expect(tag.startsWith("首触09:42·18.40·温和放量")).toBe(true);
    function Add() {
      const tree = IntradayTimelineRow({ item: long, actions, aggregate: true, closed: false });
      nodes(tree).find((n) => n.props.children === "入待买")!.props.onClick!();
      return tree;
    }
    render(<Add />);
    expect(actions.onAddBattlePlan).toHaveBeenCalledWith([item.symbol], tag, item.strategy_id);
    expect(render(<IntradayTimelineRow item={item} actions={{ ...actions, inPoolSet: new Set([item.symbol]) }}
      aggregate closed={false} />)).toMatch(/disabled=""[^>]*>已在预案/);
  });
});

describe("明细留痕", () => {
  it("非历史表格显示首触、封板、重入和最高时刻，切换时间轴隐藏候选范围", () => {
    const html = screen("display=table");
    expect(html).toContain("首触 09:42 · 触发后 +3.20%");
    expect(html).toContain("首触价 ¥18.40 · 触发后最高 +6.42% 10:18 · 累计命中 3 次");
    expect(text(html)).toContain("封板重入");
    expect(html).toContain("候选范围");
    const timeline = screen("display=timeline", []);
    expect(timeline).toContain("全天兑现摘要");
    expect(timeline).not.toMatch(/候选范围|含今日已退出/);
  });
  it.each(["split", "table"] as const)("%s 在榜为零时仍显示默认折叠区，可展开查看退出信号", (display) => {
    const html = screen("display=" + display, []);
    expect(text(html)).toContain("当前暂无入选，今日曾触发 5 只");
    expect(text(html)).toContain("含今日已退出 / 触发后封板 (1)");
    expect(html).toContain("查看全天时间轴");
    expect(html).not.toContain("样本乙");
    let clicked = false;
    const onTimeline = vi.fn();
    function Open() {
      const tree = FadedSignalsSection({ items: [faded], actions, aggregate: true, onTimeline })!;
      const buttons = nodes(tree).filter((n) => n.type === "button");
      if (!clicked) {
        clicked = true;
        buttons[0].props.onClick!();
      } else buttons[1].props.onClick!();
      return tree;
    }
    const expanded = render(<Open />);
    expect(expanded).toContain("样本乙");
    expect(expanded).toContain("退出 13:27");
    expect(expanded).toContain("闪现");
    expect(onTimeline).toHaveBeenCalledOnce();
  });
});
