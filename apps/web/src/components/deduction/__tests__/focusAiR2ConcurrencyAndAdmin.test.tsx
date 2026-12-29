import React, { act } from "react";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { reviewApi } from "@/lib/reviewApi";
import * as sopSync from "@/lib/sopSync";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { FocusProgress } from "@/types/review";
import type { ResearchPoolItem } from "@/types/terminal";
import { evaluateReviewRisk, type RiskGuardState } from "../reviewGuards";
import { useReviewPlanAdder } from "../useReviewPlanAdder";
import { cleanupAllMounts, clickEl, installDomHarness, makeTypedPanoramic, mountNode } from "./reviewDomHarness";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const DAY1 = "2026-12-29";
const DAY2 = "2026-12-30";

let client: QueryClient;
const pushToast = vi.fn();
const openGuestAuthGate = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  installDomHarness();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeView: "review",
    pushToast,
    sopPicks: [],
    researchPool: [],
  });
  useAuthStore.setState({
    authUser: { user_id: "u1", username: "u1", role: "admin", display_name: "一号" },
    accessToken: "tok-u1",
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

function AdderHarness({
  tradeDate,
  risk,
  onReady,
}: {
  tradeDate: string;
  risk: RiskGuardState;
  onReady: (fn: (sym: string, name: string) => Promise<void>) => void;
}) {
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const add = useReviewPlanAdder({
    tradeDate,
    changing: false,
    hidden: false,
    risk,
    sopPicks,
    openGuestAuthGate,
  });
  onReady(add);
  return <div data-day={tradeDate} />;
}

function makePoolItem(symbol: string): ResearchPoolItem {
  return {
    pool_id: `pool-${symbol}`,
    symbol,
    code: symbol.split(".")[0],
    name: symbol,
    source_tag: "盘后复盘加入",
    ai_grade: "A",
    pattern_label: "主线核心",
    ai_summary: {
      grade_label: "A",
      score: 80,
      industry: "算力",
      sector_zt_count: 5,
      price: 10,
      pct_chg: 3,
      vol_mult: 1.5,
      peak_chip: 9.5,
      why_watch: "承接稳固",
      key_points: [],
      action_rule: "低吸",
    },
    strike_low: null,
    strike_high: null,
    stop_price: null,
    target_price: null,
    rr_ratio: null,
    analyzed_at: "2026-12-29T09:30:00Z",
  };
}

describe("PGC-S66D Step R2B 缓存刷新、并发计划添加与离线批次卡片闭合（B4 / B5 / B6）", () => {
  it("B4: 切日或卸载后确认的首笔写入刷新真实 marketQueryKeys.userBundle(owner)，换号不污染新账号缓存", async () => {
    const readyRisk = evaluateReviewRisk(makeTypedPanoramic(DAY1), { selectedDay: DAY1 });
    client.setQueryData(marketQueryKeys.userBundle("u1"), { owner: "u1" });
    client.setQueryData(marketQueryKeys.userBundle("u2"), { owner: "u2" });
    const invSpy = vi.spyOn(client, "invalidateQueries");
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

    for (const mode of ["day-switch", "unmount", "account-switch"] as const) {
      invSpy.mockClear();
      pushToast.mockClear();
      persistSpy.mockClear();
      useAuthStore.setState({
        authUser: { user_id: "u1", username: "u1", role: "admin", display_name: "一号" },
        accessToken: "tok-u1",
        generation: 1,
      });

      let resolveAdd!: (rows: ResearchPoolItem[]) => void;
      vi.spyOn(api, "addResearchPool").mockImplementationOnce(
        () => new Promise((r) => { resolveAdd = r; })
      );

      let triggerAdd!: (sym: string, name: string) => Promise<void>;
      const mounted = mountNode(
        client,
        <AdderHarness tradeDate={DAY1} risk={readyRisk} onReady={(fn) => { triggerAdd = fn; }} />
      );
      const pending = triggerAdd("600101.SH", "算力中军");

      if (mode === "day-switch") {
        mounted.rerender(<AdderHarness tradeDate={DAY2} risk={readyRisk} onReady={(fn) => { triggerAdd = fn; }} />);
      } else if (mode === "unmount") {
        mounted.unmount();
      } else {
        act(() => {
          useAuthStore.setState({
            authUser: { user_id: "u2", username: "u2", role: "member", display_name: "二号" },
            accessToken: "tok-u2",
            generation: 2,
          });
        });
      }

      await act(async () => {
        resolveAdd([makePoolItem("600101.SH")]);
        await pending;
      });

      expect(persistSpy).not.toHaveBeenCalled();
      expect(pushToast).not.toHaveBeenCalled();
      if (mode === "account-switch") {
        expect(invSpy).not.toHaveBeenCalled();
      } else {
        expect(invSpy).toHaveBeenCalledWith({ queryKey: marketQueryKeys.userBundle("u1") });
        expect(invSpy).not.toHaveBeenCalledWith({ queryKey: marketQueryKeys.userBundle("u2") });
      }
      mounted.unmount();
    }
  });

  it("B5: 连续点击不同股票（A先B后 & B先A后乱序）均完成计划保存与池合并；同股重复去重；切日阻断", async () => {
    const readyRisk: RiskGuardState = {
      ready: true, reason: "", hardBlocked: new Set(), softWarnings: new Set(),
    };
    const savedPicks: string[] = [];
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockImplementation(async (_tok, add) => {
      savedPicks.push(...add);
      const cur = useTerminalStore.getState().sopPicks;
      useTerminalStore.setState({ sopPicks: Array.from(new Set([...cur, ...add])) });
      return true;
    });

    for (const reverseOrder of [false, true]) {
      savedPicks.length = 0;
      persistSpy.mockClear();
      useTerminalStore.setState({ sopPicks: [], researchPool: [] });

      let resolveA!: (rows: ResearchPoolItem[]) => void;
      let resolveB!: (rows: ResearchPoolItem[]) => void;
      vi.spyOn(api, "addResearchPool")
        .mockImplementationOnce(() => new Promise((r) => { resolveA = r; }))
        .mockImplementationOnce(() => new Promise((r) => { resolveB = r; }));

      let triggerAdd!: (sym: string, name: string) => Promise<void>;
      const mounted = mountNode(
        client,
        <AdderHarness tradeDate={DAY1} risk={readyRisk} onReady={(fn) => { triggerAdd = fn; }} />
      );
      const pA = triggerAdd("601609.SH", "金田股份");
      const pB = triggerAdd("600199.SH", "金种子酒");

      await act(async () => {
        if (reverseOrder) {
          resolveB([makePoolItem("600199.SH")]);
          await Promise.resolve();
          resolveA([makePoolItem("601609.SH")]);
        } else {
          resolveA([makePoolItem("601609.SH")]);
          await Promise.resolve();
          resolveB([makePoolItem("600199.SH")]);
        }
        await Promise.all([pA, pB]);
      });

      expect(new Set(savedPicks)).toEqual(new Set(["601609.SH", "600199.SH"]));
      expect(persistSpy).toHaveBeenCalledTimes(2);
      const poolSyms = new Set(useTerminalStore.getState().researchPool.map((x) => x.symbol));
      expect(poolSyms).toEqual(new Set(["601609.SH", "600199.SH"]));
      mounted.unmount();
    }

    // 同股重复点击仅最新序号保存 1 次
    persistSpy.mockClear();
    useTerminalStore.setState({ sopPicks: [], researchPool: [] });
    let r1!: (rows: ResearchPoolItem[]) => void;
    let r2!: (rows: ResearchPoolItem[]) => void;
    vi.spyOn(api, "addResearchPool")
      .mockImplementationOnce(() => new Promise((r) => { r1 = r; }))
      .mockImplementationOnce(() => new Promise((r) => { r2 = r; }));
    let triggerDup!: (sym: string, name: string) => Promise<void>;
    mountNode(client, <AdderHarness tradeDate={DAY1} risk={readyRisk} onReady={(fn) => { triggerDup = fn; }} />);
    const d1 = triggerDup("601609.SH", "金田股份");
    const d2 = triggerDup("601609.SH", "金田股份");
    await act(async () => {
      r1([makePoolItem("601609.SH")]);
      r2([makePoolItem("601609.SH")]);
      await Promise.all([d1, d2]);
    });
    expect(persistSpy).toHaveBeenCalledTimes(1);
  });

  it("B6: OpsAgentConfigCard 按显式 kind 区分离线已发布 AUTO 与历史 REPLAY，并跨轮询保留 reused 与 picks_count", async () => {
    vi.spyOn(tradingAgentApi, "adminGetAgentConfig").mockResolvedValue({
      llm: { fast_model: "", reasoning_model: "" },
      search: { enabled: true, bocha_configured: false, tavily_configured: false, status_label: "公开检索" },
      policy: { max_daily_auto_picks: 5, intraday_poll_minutes: 20 },
    } as Awaited<ReturnType<typeof tradingAgentApi.adminGetAgentConfig>>);
    const triggerSpy = vi.spyOn(tradingAgentApi, "adminTriggerSlot");
    const pollSpy = vi.spyOn(reviewApi, "getFocusAiRunStatus");

    const mounted = mountNode(client, <OpsAgentConfigCard pollIntervalMs={300} />);
    await act(async () => { await Promise.resolve(); });

    // 1. 离线已发布且复用 AUTO（picks_count = 1）绝不显示「回放」
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-off-1", status: "COMPLETED", kind: "AUTO",
      asynchronous: true, reused: true, picks_count: 1, offline_only: true,
      published_at: "2026-12-29T09:32:00Z", note: "",
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    const text1 = mounted.container.textContent;
    expect(text1).toContain("离线规则模式");
    expect(text1).toContain("已复用同日既有批次");
    expect(text1).toContain("精选 1 只");
    expect(text1).not.toContain("回放");

    // 2. 离线 AUTO 核验确空（picks_count = 0）如实显示精选 0 只，绝不显示「回放」
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-off-0", status: "COMPLETED", kind: "AUTO",
      asynchronous: true, reused: false, picks_count: 0, offline_only: true,
      published_at: "2026-12-29T09:33:00Z", note: "",
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    expect(mounted.container.textContent).toContain("精选 0 只");
    expect(mounted.container.textContent).not.toContain("回放");

    // 3. 异步轮询中 GET 返回 reused=false 时仍保留提交回执 reused=true 及终态 picks_count=2
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "auto-poll-reuse", status: "QUEUED", kind: "AUTO",
      asynchronous: true, reused: true, picks_count: null, offline_only: true,
      published_at: null, note: "",
    });
    pollSpy.mockResolvedValueOnce({
      run_id: "auto-poll-reuse", trade_date: DAY1, kind: "AUTO", status: "COMPLETED",
      offline_only: true, reused: false, picks_count: 2, cutoff_at: "", published_at: "2026-12-29T09:35:00Z", note: "",
    } as FocusProgress);
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await vi.advanceTimersByTimeAsync(400);
    });
    expect(mounted.container.textContent).toContain("已复用同日既有批次");
    expect(mounted.container.textContent).toContain("精选 2 只");
    expect(mounted.container.textContent).not.toContain("回放");

    // 4. 仅显式 kind === "REPLAY" 时展示历史离线回放
    triggerSpy.mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "replay-1", status: "COMPLETED", kind: "REPLAY",
      asynchronous: true, reused: false, picks_count: null, offline_only: true,
      published_at: null, note: "",
    });
    await act(async () => {
      clickEl(mounted.container.findButton("17:30 盘后精选与同步")!);
      await Promise.resolve();
    });
    expect(mounted.container.textContent).toContain("历史离线回放已完成");
  });
});
