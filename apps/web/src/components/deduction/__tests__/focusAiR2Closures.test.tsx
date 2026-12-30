import React, { act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import * as bookEdits from "@/lib/bookEdits";
import { renderDailyReviewPoster } from "@/lib/reviewPosterExport";
import * as sopSync from "@/lib/sopSync";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";
import { SOPWizard } from "../SOPWizard";
import { evaluateReviewRisk, type RiskGuardState } from "../reviewGuards";
import { useReviewPlanAdder } from "../useReviewPlanAdder";
import { cleanupAllMounts, clickEl, forceClickEl, installDomHarness, makeTypedPanoramic, mountNode } from "./reviewDomHarness";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const DAY1 = "2026-12-29";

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

describe("PGC-S66D Step R2B 前端阻断闭合（A2 / B1 / B7）", () => {
  it("A2: evaluateReviewRisk 严格 Fail-Closed，覆盖全部 6 类风险未知/报错/冲突反例，且 SOPWizard 双重拦截 0 写入", async () => {
    const base = makeTypedPanoramic(DAY1);

    // 6 类 Fail-Closed 反例
    const rMissingFocus = evaluateReviewRisk({ ...base, focus_watchlist: undefined }, { selectedDay: DAY1 });
    expect(rMissingFocus.ready).toBe(false);

    const legacyFocus: Record<string, unknown> = {
      ...base.focus_watchlist!,
      risk_status: undefined,
      risk_version: undefined,
      hard_blocked_symbols: undefined,
      soft_warning_symbols: undefined,
      blocked_symbols: ["600199.SH"],
    };
    const rMissingStatus = evaluateReviewRisk(
      { ...base, focus_watchlist: legacyFocus as unknown as HotmoneyReviewPayload["focus_watchlist"] },
      { selectedDay: DAY1 }
    );
    expect(rMissingStatus.ready).toBe(false);
    expect(rMissingStatus.hardBlocked.has("600199.SH")).toBe(true);

    const rConflict = evaluateReviewRisk(
      makeTypedPanoramic(DAY1, {
        focus_watchlist: {
          ...base.focus_watchlist!,
          risk_status: "READY",
          ai_judge: { ...base.focus_watchlist!.ai_judge!, status: "NOT_PUBLISHED" },
        },
      }),
      { selectedDay: DAY1 }
    );
    expect(rConflict.ready).toBe(false);

    const rMissingLists = evaluateReviewRisk(
      makeTypedPanoramic(DAY1, {
        focus_watchlist: {
          ...base.focus_watchlist!,
          risk_status: "READY",
          hard_blocked_symbols: undefined,
          soft_warning_symbols: undefined,
        },
      }),
      { selectedDay: DAY1 }
    );
    expect(rMissingLists.ready).toBe(false);

    const rWarmError = evaluateReviewRisk(base, { selectedDay: DAY1, error: true });
    expect(rWarmError.ready).toBe(false);
    const rWarmLoading = evaluateReviewRisk(base, { selectedDay: DAY1, loading: true });
    expect(rWarmLoading.ready).toBe(false);

    const rExplicitUnavail = evaluateReviewRisk(
      makeTypedPanoramic(DAY1, {
        focus_watchlist: { ...base.focus_watchlist!, risk_status: "UNAVAILABLE" },
      }),
      { selectedDay: DAY1 }
    );
    expect(rExplicitUnavail.ready).toBe(false);

    // 真实挂载 useReviewPlanAdder：缺 focus_watchlist 与刷新报错均 0 写入
    const addSpy = vi.spyOn(api, "addResearchPool");
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks");
    let triggerAdd!: (sym: string, name: string) => Promise<void>;
    const mAdder = mountNode(
      client,
      <AdderHarness tradeDate={DAY1} risk={rMissingFocus} onReady={(fn) => { triggerAdd = fn; }} />
    );
    await act(async () => { await triggerAdd("600101.SH", "算力中军"); });
    mAdder.rerender(<AdderHarness tradeDate={DAY1} risk={rWarmError} onReady={(fn) => { triggerAdd = fn; }} />);
    await act(async () => { await triggerAdd("600101.SH", "算力中军"); });
    expect(addSpy).not.toHaveBeenCalled();
    expect(persistSpy).not.toHaveBeenCalled();
    mAdder.unmount();

    // 真实挂载 SOPWizard：风险不可用时 UI 禁用 + 处理函数双拦截（dailyReview === 0, editBook === 0）
    const dailyReviewSpy = vi.spyOn(api, "dailyReview");
    const editBookSpy = vi.spyOn(bookEdits, "editBook");
    act(() => {
      useTerminalStore.setState({
        bookBase: { owner: "u1", revision: 1, regime: "发酵", theme: "算力", picks: [] },
        sopRegime: "发酵",
        sopTheme: "算力",
        sopPicks: ["600199.SH"],
      });
    });
    const mWiz = mountNode(
      client,
      <SOPWizard
        tradeDate={DAY1}
        playScript={base.play_script}
        blocked={new Set(["600199.SH"])}
        riskReady={false}
        riskReason="当日收盘归档尚未发布，已暂停写入"
      />
    );
    const aiBtn = mWiz.container.findButton("深度推演")!;
    const saveBtn = mWiz.container.findButton("保存明日计划")!;
    expect(aiBtn.disabled).toBe(true);
    expect(saveBtn.disabled).toBe(true);
    await act(async () => {
      forceClickEl(aiBtn);
      forceClickEl(saveBtn);
      await Promise.resolve();
    });
    expect(dailyReviewSpy).not.toHaveBeenCalled();
    expect(editBookSpy).not.toHaveBeenCalled();

    // 即使 riskReady === true，若 notes.add 含硬禁股 600199.SH，保存明日计划必须拦截且 editBook === 0
    mWiz.rerender(
      <SOPWizard
        tradeDate={DAY1}
        playScript={base.play_script}
        blocked={new Set(["600199.SH"])}
        riskReady={true}
        riskReason=""
      />
    );
    await act(async () => {
      clickEl(mWiz.container.findButton("保存明日计划")!);
      await Promise.resolve();
    });
    expect(editBookSpy).not.toHaveBeenCalled();
    expect(pushToast).toHaveBeenLastCalledWith(expect.objectContaining({ tone: "warn" }));
  });

  it("B1: 缺 noodle_stats 的旧 noodle_warnings={} 与缺 tier_a 数组的 UNAVAILABLE 载荷零崩溃、海报安全、0 写入", () => {
    const base = makeTypedPanoramic(DAY1);
    const emptyNoodlePayload = {
      ...base,
      noodle_warnings: {},
    } as unknown as HotmoneyReviewPayload;
    const html1 = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ReviewOverviewFlow
          tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false} isAdmin={false}
          panoramic={emptyNoodlePayload} sopPicks={[]}
          onSelectDate={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onJumpTheme={vi.fn()}
        />
      </QueryClientProvider>
    );
    expect(html1).toContain("炸板 — · 跌停 —");
    expect(html1).not.toMatch(/NaN|undefined|Infinity/);

    const sparseFocusPayload = {
      ...base,
      focus_watchlist: { risk_status: "UNAVAILABLE", ai_judge: { status: "NOT_PUBLISHED" } },
    } as unknown as HotmoneyReviewPayload;
    const html2 = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <ReviewOverviewFlow
          tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false} isAdmin={false}
          panoramic={sparseFocusPayload} sopPicks={[]}
          onSelectDate={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onJumpTheme={vi.fn()}
        />
      </QueryClientProvider>
    );
    expect(html2).toContain("当日收盘归档尚未发布");
    expect(html2).not.toContain("+ 今日预案");
    expect(html2).not.toContain("严守空仓纪律");

    const ctxStub = new Proxy(
      { measureText: (s: string) => ({ width: s.length * 10 }), createLinearGradient: () => ({ addColorStop: () => {} }), createRadialGradient: () => ({ addColorStop: () => {} }) },
      { get: (t, k) => (k in t ? (t as Record<PropertyKey, unknown>)[k] : () => {}) }
    );
    vi.spyOn(document, "createElement").mockReturnValue({ width: 0, height: 0, getContext: () => ctxStub } as unknown as HTMLElement);
    expect(() => renderDailyReviewPoster(emptyNoodlePayload, [], "midnight")).not.toThrow();
    expect(() => renderDailyReviewPoster(sparseFocusPayload, [], "midnight")).not.toThrow();
  });

  it("B7: 风险收紧导致空池（RISK_TIGHTENED）绝不误归因为模型全剔除，对照 MODEL_ALL_REJECTED / RULE_EMPTY / 中性空态", () => {
    const base = makeTypedPanoramic(DAY1);
    const renderFocus = (judgePatch: Record<string, unknown>) =>
      renderToStaticMarkup(
        <QueryClientProvider client={client}>
          <ReviewOverviewFlow
            tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false} isAdmin={false}
            panoramic={makeTypedPanoramic(DAY1, {
              focus_watchlist: {
                ...base.focus_watchlist!,
                tier_a: [], tier_b: [], tier_c: [],
                ai_judge: { ...base.focus_watchlist!.ai_judge!, ...judgePatch },
              },
            })}
            sopPicks={[]} onSelectDate={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onJumpTheme={vi.fn()}
          />
        </QueryClientProvider>
      );

    // 1. 模型拒绝甲、保留乙，随后乙被最新硬禁移出 -> RISK_TIGHTENED + stale=true
    const tightened = renderFocus({
      status: "COMPLETED", model_invoked: true, stale: true,
      empty_reason: "RISK_TIGHTENED", candidate_count: 2, rejected_count: 1,
    });
    expect(tightened).toContain("受最新风控收紧影响，原入选项已移出展示池");
    expect(tightened).not.toContain("候选全部降噪剔除");

    // 2. 真正全部被模型拒绝 -> MODEL_ALL_REJECTED
    const allRej = renderFocus({
      status: "COMPLETED", model_invoked: true, stale: false,
      empty_reason: "MODEL_ALL_REJECTED", candidate_count: 2, rejected_count: 2,
    });
    expect(allRej).toContain("联合研判完成 · 候选全部降噪剔除，严守空仓纪律");

    // 3. 规则空池 -> RULE_EMPTY
    const ruleEmpty = renderFocus({
      status: "COMPLETED", model_invoked: false, stale: false,
      empty_reason: "RULE_EMPTY", candidate_count: 0, rejected_count: 0,
    });
    expect(ruleEmpty).toContain("量化规则筛选完成 · 无达标标的，严守空仓纪律");

    // 4. 仅存在部分拒绝且无法证明全剔除（empty_reason=null, candidate_count=2, rejected_count=1）-> 中性空池提示
    const neutral = renderFocus({
      status: "COMPLETED", model_invoked: true, stale: false,
      empty_reason: null, candidate_count: 2, rejected_count: 1,
    });
    expect(neutral).toContain("今日无满足主线与风控门槛的次日关注标的，严守空仓纪律");
    expect(neutral).not.toContain("候选全部降噪剔除");
  });
});
