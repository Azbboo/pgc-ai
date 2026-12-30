import React, { act } from "react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import * as sopSync from "@/lib/sopSync";
import { ReadingPosition } from "@/stores/readingPosition";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse, StrategyHistoryItem, StrategyHistorySummary, StrategyPerformancePayload } from "@/types/terminal";
import { DeductionWorkspace } from "../DeductionWorkspace";
import { SignalReview } from "../SignalReview";
import { FocusAiJudgeBar } from "../briefing/FocusAiJudgeBar";
import { cleanupAllMounts, clickEl, installDomHarness, makeTypedPanoramic, mountNode } from "./reviewDomHarness";

const { search, setFilters, replace } = vi.hoisted(() => ({
  search: new URLSearchParams(),
  setFilters: vi.fn(),
  replace: vi.fn(),
}));

vi.mock("next/dynamic", () => ({
  default: () => function DynamicSignalReview(props: Record<string, unknown>) {
    return React.createElement(SignalReview as React.ComponentType<Record<string, unknown>>, props);
  },
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  useSearchParams: () => search,
}));
vi.mock("@/components/theme/discoveryRoute", async (load) => ({
  ...await load<typeof import("@/components/theme/discoveryRoute")>(),
  setFilters,
}));

const DAY1 = "2026-12-29";
const DAY2 = "2026-12-30";

const jsonResp = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let client: QueryClient;
const pushToast = vi.fn();
const activeMounts: Array<{ unmount: () => void }> = [];

function trackMount<T extends { unmount: () => void }>(mounted: T): T {
  activeMounts.push(mounted);
  return mounted;
}

beforeEach(() => {
  vi.useFakeTimers();
  installDomHarness();
  activeMounts.length = 0;
  for (const k of Array.from(search.keys())) search.delete(k);
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeView: "review",
    pushToast,
    dayIdx: 0,
    places: new ReadingPosition(),
    rollingDays: [{ iso: DAY1, ceil: 5 } as RollingDayPulse, { iso: DAY2, ceil: 4 } as RollingDayPulse],
  });
  useAuthStore.setState({
    authUser: { user_id: "admin-1", username: "admin", role: "admin", display_name: "管理员" },
    accessToken: "admin-tok-1",
    generation: 1,
  });
});

afterEach(async () => {
  cleanupAllMounts();
  while (activeMounts.length > 0) {
    const m = activeMounts.pop();
    try { m?.unmount(); } catch { /* already unmounted */ }
  }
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

describe("PGC-S66D 真实挂载生命周期回归（P1-06 / P1-07 / P1-13）", () => {
  it.each(["day", "account", "privacyMode", "hideSymbols", "hideResearch", "unmount"] as const)(
    "FocusAiJudgeBar 提交中发生 %s 立即触发 AbortSignal 并清理副作用",
    async (trigger) => {
      const invalidateSpy = vi.spyOn(client, "invalidateQueries");
      let capturedSignal: AbortSignal | undefined;
      let resolvePost!: (res: Response) => void;
      vi.stubGlobal("fetch", vi.fn((_url: string, init?: RequestInit) => {
        capturedSignal = init?.signal ?? undefined;
        return new Promise<Response>((resolve) => { resolvePost = resolve; });
      }));

      const data = makeTypedPanoramic(DAY1).focus_watchlist!;
      const mounted = mountNode(
        client,
        <FocusAiJudgeBar tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false}
          isAdmin={true} hidden={false} data={data} pollIntervalMs={1000} />
      );
      act(() => { clickEl(mounted.container.findButton("重新研判")!); });
      expect(capturedSignal).toBeDefined();
      expect(capturedSignal!.aborted).toBe(false);

      if (trigger === "day") {
        mounted.rerender(
          <FocusAiJudgeBar tradeDate={DAY2} selectedDay={DAY2} changing={false} historical={false}
            isAdmin={true} hidden={false} data={data} pollIntervalMs={1000} />
        );
      } else if (trigger === "account") {
        act(() => {
          useAuthStore.setState({
            authUser: { user_id: "admin-2", username: "admin2", role: "admin", display_name: "二号" },
            accessToken: "admin-tok-2",
            generation: 2,
          });
        });
      } else if (trigger === "unmount") {
        mounted.unmount();
      } else {
        act(() => { useTerminalStore.setState({ [trigger]: true }); });
      }

      expect(capturedSignal!.aborted).toBe(true);
      await act(async () => {
        resolvePost(jsonResp({ run_id: "r1", trade_date: DAY1, kind: "MANUAL", status: "COMPLETED", offline_only: false, cutoff_at: "", published_at: null, note: "" }, 202));
        await Promise.resolve();
      });
      expect(invalidateSpy).not.toHaveBeenCalled();
      expect(pushToast).not.toHaveBeenCalled();
      if (trigger !== "unmount") mounted.unmount();
    }
  );

  it.each(["day", "account", "privacyMode", "hideSymbols", "hideResearch", "unmount"] as const)(
    "FocusAiJudgeBar 202 轮询等待中发生 %s 立即中止信号、清除定时器且 0 脏更新",
    async (trigger) => {
      const invalidateSpy = vi.spyOn(client, "invalidateQueries");
      let capturedSignal: AbortSignal | undefined;
      const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
        capturedSignal = init?.signal ?? undefined;
        return Promise.resolve(jsonResp({
          run_id: "r-poll", trade_date: DAY1, kind: "MANUAL", status: "QUEUED",
          offline_only: false, cutoff_at: "2026-12-29T09:30:00Z", published_at: null, note: "",
        }, 202));
      });
      vi.stubGlobal("fetch", fetchMock);

      const data = makeTypedPanoramic(DAY1).focus_watchlist!;
      const mounted = mountNode(
        client,
        <FocusAiJudgeBar tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false}
          isAdmin={true} hidden={false} data={data} pollIntervalMs={2000} />
      );
      await act(async () => {
        clickEl(mounted.container.findButton("重新研判")!);
        await Promise.resolve();
      });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(vi.getTimerCount()).toBeGreaterThan(0);

      if (trigger === "day") {
        mounted.rerender(
          <FocusAiJudgeBar tradeDate={DAY2} selectedDay={DAY2} changing={false} historical={false}
            isAdmin={true} hidden={false} data={data} pollIntervalMs={2000} />
        );
      } else if (trigger === "account") {
        act(() => {
          useAuthStore.setState({
            authUser: { user_id: "admin-2", username: "admin2", role: "admin", display_name: "二号" },
            accessToken: "admin-tok-2",
            generation: 2,
          });
        });
      } else if (trigger === "unmount") {
        mounted.unmount();
      } else {
        act(() => { useTerminalStore.setState({ [trigger]: true }); });
      }

      expect(capturedSignal!.aborted).toBe(true);
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
      expect(fetchMock).toHaveBeenCalledTimes(1);
      expect(vi.getTimerCount()).toBe(0);
      expect(invalidateSpy).not.toHaveBeenCalled();
      expect(pushToast).not.toHaveBeenCalled();
      if (trigger !== "unmount") mounted.unmount();
    }
  );

  it.each(["day-switch", "unmount"] as const)(
    "P1-07: DeductionWorkspace 延迟 addResearchPool 期间 %s 后，persistSopPicks 与旧股提示均为 0",
    async (mode) => {
      const p1 = makeTypedPanoramic(DAY1);
      const p2 = makeTypedPanoramic(DAY2);
      client.setQueryData(["review", "cycle", DAY1], p1);
      client.setQueryData(["review", "cycle", DAY2], p2);

      let resolveAdd!: (rows: Array<{ symbol: string }>) => void;
      const addSpy = vi.spyOn(api, "addResearchPool").mockImplementation(
        () => new Promise((resolve) => { resolveAdd = resolve as typeof resolveAdd; }) as ReturnType<typeof api.addResearchPool>
      );
      const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

      const mounted = mountNode(client, <DeductionWorkspace />);
      const addBtn = mounted.container.findButton("+计划");
      expect(addBtn).not.toBeNull();
      act(() => { clickEl(addBtn!); });
      expect(addSpy).toHaveBeenCalledTimes(1);

      if (mode === "day-switch") {
        act(() => { useTerminalStore.setState({ dayIdx: 1 }); });
      } else {
        mounted.unmount();
      }

      await act(async () => {
        resolveAdd([{ symbol: "600101.SH" }]);
        await Promise.resolve();
        await Promise.resolve();
      });

      expect(persistSpy).not.toHaveBeenCalled();
      expect(pushToast).not.toHaveBeenCalled();
      if (mode !== "unmount") mounted.unmount();
    }
  );

  it("P1-06: 冷开 /review?tab=signals 主动拉取同日风险；冷缓存、同日缓存与跨日占位三态均不静默失效", async () => {
    search.set("tab", "signals");
    useTerminalStore.setState({ dayIdx: 1 });
    const reviewSpy = vi.spyOn(api, "hotmoneyReview").mockImplementation(
      () => new Promise(() => {})
    );
    const historySummary: StrategyHistorySummary = {
      verified: 1, total: 1, win_rate: 100, noodles: 0,
      avg_primary_pct: 2, avg_close_pct: 2, is_split_trail: false, is_auction: false,
    };
    const makeHistoryItem = (tradeDate: string): StrategyHistoryItem => ({
      version_id: "v1", trade_date: tradeDate, strategy_id: "first_board", strategy_name: "首板",
      symbol: "600101.SH", code: "600101", name: "算力中军", industry: "算力",
      rank_idx: 1, score: 88, grade: "A", entry_close: 12.5, pct_chg: 10.0, amount_yi: 8.5,
      emotion_stage: "ferment", emotion_label: "发酵", emotion_temp: 60, sector_zt_count: 6,
      reason_brief: "共振", next_trade_date: null, next_open_pct: 1.5, next_high_pct: 4.0,
      next_close_pct: 3.0, primary_pct: 3.0, t3_max_pct: null, t3_close_pct: null,
      t5_max_pct: null, t5_close_pct: null, is_big_noodle: false, outcome_status: "COMPLETE",
    });
    const historyPayload = { total: 1, summary: historySummary, items: [makeHistoryItem(DAY2)] };
    const perfPayload: StrategyPerformancePayload = {
      window_days: 45, emotion_stages: [], leaderboard: [],
      equity_series: [], benchmark_curve: [], heatmap: [],
    };
    vi.spyOn(api, "strategyPerformance").mockResolvedValue(perfPayload);
    vi.spyOn(api, "strategyHistory").mockResolvedValue(historyPayload);
    const addSpy = vi.spyOn(api, "addResearchPool").mockResolvedValue(
      [{ symbol: "600101.SH" }] as Awaited<ReturnType<typeof api.addResearchPool>>
    );
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

    client.setQueryData(["signals/history", 45, "", "ALL"], historyPayload);
    client.setQueryData(["signals/history", 45, "", "ALL", DAY1], {
      ...historyPayload,
      items: [makeHistoryItem(DAY1)],
    });

    // 1. 冷缓存：立即触发 hotmoneyReview(DAY2) 拉取同日风险状态，且按钮禁用并展示明确提示
    const cold = trackMount(mountNode(client, <DeductionWorkspace />));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(reviewSpy).toHaveBeenCalledWith(DAY2);
    const coldBtn = cold.container.findButton("+ 明日观察");
    expect(coldBtn).not.toBeNull();
    expect(coldBtn!.disabled).toBe(true);
    expect(cold.container.textContent).toContain("正在核验当日风险清单");
    cold.unmount();

    // 2. 已有同日就绪缓存（非加载中）：允许正常写入
    client.removeQueries({ queryKey: ["review", "cycle", DAY2] });
    client.setQueryData(["review", "cycle", DAY2], makeTypedPanoramic(DAY2));
    const warm = trackMount(mountNode(client, <DeductionWorkspace />));
    await act(async () => { await vi.advanceTimersByTimeAsync(50); });
    const addBtn = warm.container.findButton("+ 明日观察");
    expect(addBtn).not.toBeNull();
    expect(addBtn!.disabled).toBe(false);
    await act(async () => { clickEl(addBtn!); await Promise.resolve(); await Promise.resolve(); });
    expect(addSpy).toHaveBeenCalledTimes(1);
    expect(persistSpy).toHaveBeenCalledTimes(1);

    // 3. 跨日占位（切到 DAY1 但 DAY1 仍在加载中，保留 DAY2 占位数据）：不放行写入且按钮明确禁用
    addSpy.mockClear();
    persistSpy.mockClear();
    await act(async () => {
      useTerminalStore.setState({ dayIdx: 0 });
      await Promise.resolve();
      await Promise.resolve();
    });
    const placeholderBtn = warm.container.findButton("+ 明日观察");
    expect(placeholderBtn).not.toBeNull();
    expect(placeholderBtn!.disabled).toBe(true);
    expect(warm.container.textContent).toContain("交易日切换同步中");
    expect(addSpy).not.toHaveBeenCalled();
    warm.unmount();
  });
});
