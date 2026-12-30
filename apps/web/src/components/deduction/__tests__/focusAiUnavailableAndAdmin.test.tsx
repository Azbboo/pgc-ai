import React, { act } from "react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";
import { renderDailyReviewPoster } from "@/lib/reviewPosterExport";
import { reviewApi } from "@/lib/reviewApi";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { DragonTigerSection, FocusProgress } from "@/types/review";
import { DragonTigerPanel } from "../DragonTigerPanel";
import { HotmoneyHoldingsPanel } from "../HotmoneyHoldingsPanel";
import { SeatLeaderboardPanel } from "../SeatLeaderboardPanel";
import { boardRows, buildFlagSets } from "../lhbHelpers";
import * as reviewGuards from "../reviewGuards";
import { cleanupAllMounts, clickEl, installDomHarness, makeTypedPanoramic, mountNode } from "./reviewDomHarness";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const DAY = "2026-12-29";

let client: QueryClient;
const pushToast = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  installDomHarness();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "review", pushToast });
  useAuthStore.setState({
    authUser: { user_id: "admin-1", username: "admin", role: "admin", display_name: "管理员" },
    accessToken: "admin-tok",
    generation: 1,
  });
});

afterEach(async () => {
  cleanupAllMounts();
  client.clear();
  await act(async () => {
    await Promise.resolve();
    await vi.runOnlyPendingTimersAsync();
    await Promise.resolve();
  });
  vi.clearAllTimers();
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("PGC-S66D 空态零崩溃、风险未知零写入与旧管理触发异步态（P0-04 / P0-05 / P1-08）", () => {
  it("P0-04 & P0-05: 真实空态与缺字段龙虎榜 0 崩溃，同股由硬禁转入 NOT_PUBLISHED/UNAVAILABLE 时全部写入为 0", async () => {
    const unavailablePayload = makeTypedPanoramic(DAY, {
      focus_watchlist: {
        ...makeTypedPanoramic(DAY).focus_watchlist!,
        risk_status: "UNAVAILABLE",
        hard_blocked_symbols: [],
        soft_warning_symbols: [],
        blocked_symbols: [],
        tier_a: [], tier_b: [], tier_c: [], avoid_zone: [], rejected_items: [],
        ai_judge: { status: "NOT_PUBLISHED", model_invoked: false, cutoff_at: "2026-12-29T09:30:00Z", note: "收盘资料尚未核齐，暂停筛选。" },
      },
      dragon_tiger: {} as DragonTigerSection,
    });

    // 1. lhbHelpers 面对旧 {} 载荷不崩溃
    expect(boardRows(unavailablePayload.dragon_tiger, {
      category: "all", trader: "", query: "", sort: "lhb_net_yi", ascending: false,
    }, buildFlagSets(unavailablePayload.capital_camps))).toEqual([]);

    // 2. reviewPosterExport 面对不可用空态不崩溃
    expect(() => renderDailyReviewPoster(unavailablePayload, [], "midnight", "red-up")).not.toThrow();

    // 3. DragonTigerPanel 面对 {} + UNAVAILABLE 0 崩溃且展示不可用提示
    const addSpy = vi.fn();
    const evalRisk = (reviewGuards as Record<string, unknown>).evaluateReviewRisk as
      | ((d?: ReturnType<typeof makeTypedPanoramic> | null, o?: { selectedDay?: string }) => {
          ready: boolean; reason: string; hardBlocked: Set<string>;
        })
      | undefined;
    expect(typeof evalRisk).toBe("function");
    const riskUnavail = evalRisk!(unavailablePayload, { selectedDay: DAY });
    expect(riskUnavail.ready).toBe(false);

    const lhbMount = mountNode(
      client,
      <DragonTigerPanel
        hotmoneySub="lhb"
        onChangeSub={vi.fn()}
        data={unavailablePayload.dragon_tiger}
        capitalCamps={unavailablePayload.capital_camps}
        historical={false}
        riskReady={riskUnavail.ready}
        riskReason={riskUnavail.reason}
        blockedSymbols={riskUnavail.hardBlocked}
        sopPicks={[]}
        onSelectStock={vi.fn()}
        onAddToPlan={addSpy}
      />
    );
    expect(lhbMount.container.textContent).toContain("尚未发布");
    lhbMount.unmount();

    // 4. SeatLeaderboardPanel + HotmoneyHoldingsPanel：同股 600199.SH 从硬禁 -> NOT_PUBLISHED -> UNAVAILABLE，写入次数严格为 0
    vi.spyOn(reviewApi, "seatLeaderboard").mockResolvedValue({
      days: 30, actual_days: 20, group_by: "trader", verified_only: true, total: 1,
      items: [{
        key: "游资甲", display_name: "游资甲", role_type: "HOT", tier: "S", style_tag: "主线合力",
        branches: [{ seat_name: "营业部A", count: 5, buy_yi: 4.5 }],
        appearances: 5, buy_count: 5, verified_buy_count: 5, total_buy_yi: 4.5, total_net_yi: 3.2,
        avg_buy_wan: 6400, tracked_calls: 5, t1_win_rate: 60, t1_open_avg_pct: 2, t1_close_avg_pct: 3,
        t3_close_avg_pct: 5, noodle_rate: 10, top_industries: ["算力"], latest_trade_date: DAY,
        latest_stock: "硬禁跌停股", latest_symbol: "600199.SH",
      }],
    });
    vi.spyOn(reviewApi, "seatDossier").mockResolvedValue({
      trader_name: "游资甲", trade_date: DAY, scan_days: 30, profile_hint: "", shared_branch_risk: false,
      style_tag: "主线合力", style_tone: "optic", style_verdict: "稳健",
      stats: {
        total_appearances: 5, buy_appearances: 5, high_conf_count: 5, high_conf_ratio_pct: 100,
        avg_buy_wan: 6400, total_net_yi: 3.2, tracked_next_count: 5,
        next_win_rate_pct: 60, next_open_avg_pct: 2, next_close_avg_pct: 3, t3_close_avg_pct: 5, noodle_rate_pct: 10,
      },
      preferred_industries: [],
      branches: [{ seat_name: "营业部A", count: 5 }],
      recent_trades: [{
        trade_date: DAY, symbol: "600199.SH", code: "600199", name: "硬禁跌停股", industry: "综合",
        side: "BUY", buy_wan: 3000, sell_wan: 0, net_wan: 3000, seat_name: "营业部A",
        auth_grade: "HIGH", auth_label: "高可信", auth_reason: "", event_pct_chg: -10,
        next_open_pct: null, next_close_pct: null, t3_close_pct: null, next_verdict: "待验",
      }],
    });
    vi.spyOn(reviewApi, "stockHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, total: 1,
      items: [{
        symbol: "600199.SH", stock_name: "硬禁跌停股", industry: "综合", latest_close: 8.1, latest_pct_chg: -10,
        est_holding_yi: 1.2, est_holding_wan: 12000, active_holding_yi: 1.2, total_buy_yi: 1.5, total_sell_yi: 0.3,
        holder_count: 1, active_holder_count: 1, watch_holder_count: 0, suspected_exit_count: 0,
        weighted_unrealized_pct: -8, latest_buy_date: DAY, overall_status: "ACTIVE", overall_status_label: "在场",
        holders: [],
      }],
    });
    vi.spyOn(reviewApi, "traderHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, total: 0, items: [],
    });

    const states = [
      evalRisk!(makeTypedPanoramic(DAY), { selectedDay: DAY }),
      evalRisk!(unavailablePayload, { selectedDay: DAY }),
      evalRisk!(
        makeTypedPanoramic(DAY, {
          focus_watchlist: { ...unavailablePayload.focus_watchlist!, ai_judge: { status: "UNAVAILABLE", model_invoked: false } },
        }),
        { selectedDay: DAY }
      ),
    ];

    for (const r of states) {
      const seatMount = mountNode(
        client,
        <SeatLeaderboardPanel tradeDate={DAY} riskReady={r.ready} riskReason={r.reason}
          blockedSymbols={r.hardBlocked} onSelectStock={vi.fn()} onAddToPlan={addSpy} />
      );
      await act(async () => { await vi.advanceTimersByTimeAsync(50); });
      for (const b of seatMount.container.findAllButtons("+计划")) clickEl(b);
      seatMount.unmount();

      const holdMount = mountNode(
        client,
        <HotmoneyHoldingsPanel hotmoneySub="holdings" onChangeSub={vi.fn()} tradeDate={DAY}
          riskReady={r.ready} riskReason={r.reason} blockedSymbols={r.hardBlocked}
          sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={addSpy} />
      );
      await act(async () => { await vi.advanceTimersByTimeAsync(50); });
      for (const b of holdMount.container.findAllButtons("+计划")) clickEl(b);
      holdMount.unmount();
    }
    expect(addSpy).not.toHaveBeenCalled();
  });

  it("P1-08: OpsAgentConfigCard 正确处理 QUEUED->COMPLETED 轮询、FAILED、reused、SKIPPED 与卸载中止", async () => {
    vi.spyOn(tradingAgentApi, "adminGetAgentConfig").mockResolvedValue({
      llm: { fast_model: "", reasoning_model: "" },
      search: { enabled: true, bocha_configured: false, tavily_configured: false, status_label: "公开检索" },
      policy: { max_daily_auto_picks: 5, intraday_poll_minutes: 20 },
    } as Awaited<ReturnType<typeof tradingAgentApi.adminGetAgentConfig>>);

    const triggerSpy = vi.spyOn(tradingAgentApi, "adminTriggerSlot");
    const pollSpy = vi.spyOn(reviewApi, "getFocusAiRunStatus");

    const mounted = mountNode(client, <OpsAgentConfigCard pollIntervalMs={500} />);
    await act(async () => { await Promise.resolve(); });

    // 1. 异步 QUEUED -> RUNNING -> COMPLETED：绝不虚报「产出 0 只」
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-1", status: "QUEUED", kind: "AUTO",
      asynchronous: true, reused: false, picks_count: null, offline_only: false, trade_date: DAY,
    });
    pollSpy
      .mockResolvedValueOnce({
        run_id: "auto-1", trade_date: DAY, kind: "AUTO", status: "RUNNING",
        offline_only: false, cutoff_at: "", published_at: null, note: "",
      } as FocusProgress)
      .mockResolvedValueOnce({
        run_id: "auto-1", trade_date: DAY, kind: "AUTO", status: "COMPLETED",
        offline_only: false, cutoff_at: "", published_at: "2026-12-29T09:35:00Z", note: "",
      } as FocusProgress);

    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await vi.advanceTimersByTimeAsync(600);
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(pollSpy).toHaveBeenCalledTimes(2);
    expect(pushToast).toHaveBeenLastCalledWith(expect.objectContaining({ tone: "info" }));
    expect(JSON.stringify(pushToast.mock.calls.at(-1))).not.toContain("产出标的 0 只");

    // 2. FAILED：明确失败，绝不报已完成产出 0 只
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-2", status: "FAILED", kind: "AUTO",
      asynchronous: true, reused: false, picks_count: null, offline_only: false, note: "缺少收盘行情",
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    expect(pushToast).toHaveBeenLastCalledWith(expect.objectContaining({ tone: "danger" }));
    expect(JSON.stringify(pushToast.mock.calls.at(-1))).not.toContain("已完成");

    // 3. reused=true + 真实 picks_count=3
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-3", status: "COMPLETED", kind: "AUTO",
      asynchronous: true, reused: true, picks_count: 3, offline_only: false,
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    expect(pushToast).toHaveBeenLastCalledWith(expect.objectContaining({
      title: "17:30 盘后精选与同步 已复用同日完成批次",
      description: expect.stringContaining("精选 3 只"),
      tone: "success",
    }));

    // 4. SKIPPED 同步槽
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "PREMARKET_0845", run_id: null, status: "SKIPPED",
      asynchronous: false, reused: false, picks_count: null, offline_only: false,
    });
    await act(async () => {
      clickEl(mounted.container.findButton("08:45 盘前早报")!);
      await Promise.resolve();
    });
    expect(pushToast).toHaveBeenLastCalledWith(expect.objectContaining({
      title: "08:45 盘前早报 已跳过",
      tone: "info",
    }));

    // 5. 轮询中卸载：AbortSignal 立即中止，0 泄漏定时器，0 旧 Toast
    pushToast.mockClear();
    pollSpy.mockClear();
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-abort", status: "QUEUED", kind: "AUTO",
      asynchronous: true, reused: false, picks_count: null, offline_only: false,
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    expect(vi.getTimerCount()).toBeGreaterThan(0);
    mounted.unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(pollSpy).not.toHaveBeenCalled();
    expect(pushToast).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});
