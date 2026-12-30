import React, { act } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import * as bookEdits from "@/lib/bookEdits";
import { reviewApi } from "@/lib/reviewApi";
import { renderDailyReviewPoster } from "@/lib/reviewPosterExport";
import * as sopSync from "@/lib/sopSync";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { FocusProgress, HotmoneyReviewPayload } from "@/types/review";
import type { ResearchPoolItem } from "@/types/terminal";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";
import { SOPWizard } from "../SOPWizard";
import { canWriteReviewSymbol, evaluateReviewRisk, type RiskGuardState } from "../reviewGuards";
import { useReviewPlanAdder } from "../useReviewPlanAdder";
import { cleanupAllMounts, clickEl, forceClickEl, installDomHarness, makeTypedPanoramic, mountNode } from "./reviewDomHarness";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const DAY1 = "2026-12-29";
const DAY2 = "2026-12-30";

let client: QueryClient;
const pushToast = vi.fn();
const openGuestAuthGate = vi.fn();

const jsonResp = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function makePoolItem(symbol: string): ResearchPoolItem {
  return {
    pool_id: `pool-${symbol}`, symbol, code: symbol.split(".")[0], name: symbol,
    source_tag: "盘后复盘加入", ai_grade: "A", pattern_label: "主线核心",
    ai_summary: {
      grade_label: "A", score: 80, industry: "算力", sector_zt_count: 5,
      price: 10, pct_chg: 3, vol_mult: 1.5, peak_chip: 9.5,
      why_watch: "承接稳固", key_points: [], action_rule: "低吸",
    },
    strike_low: null, strike_high: null, stop_price: null, target_price: null,
    rr_ratio: null, analyzed_at: "2026-12-29T09:30:00Z",
  };
}

function AdderHarness({
  tradeDate, risk, hidden = false, onReady,
}: {
  tradeDate: string;
  risk: RiskGuardState;
  hidden?: boolean;
  onReady: (fn: (sym: string, name: string) => Promise<void>) => void;
}) {
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const add = useReviewPlanAdder({ tradeDate, changing: false, hidden, risk, sopPicks, openGuestAuthGate });
  onReady(add);
  return <div data-day={tradeDate} data-hidden={String(hidden)} />;
}

beforeEach(() => {
  vi.useFakeTimers();
  installDomHarness();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeView: "review", pushToast, openGuestAuthGate, sopPicks: [], researchPool: [],
  });
  useAuthStore.setState({
    authUser: { user_id: "u1", username: "u1", role: "member", display_name: "普通会员" },
    accessToken: "tok-u1", generation: 1,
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

describe("PGC-S66D Step R3B 定点精修全闭环（P0-02 / P1-02 / P1-03 / P1-05 / P1-06 / R3A Replay）", () => {
  it("P0-02: 缺 risk_version 或 risk_version=null 的混合旧载荷禁止授权写入并保留显式硬禁；v2 对照正常", async () => {
    const makeMixed = (versionField: "omit" | "null" | "v2") => {
      const fw: Record<string, unknown> = {
        risk_status: "READY",
        hard_blocked_symbols: ["600199.SH"],
        soft_warning_symbols: [],
        blocked_symbols: [],
        tier_a: [], tier_b: [], tier_c: [], avoid_zone: [],
        ai_judge: null,
        summary: { tier_a_count: 0, tier_b_count: 0, tier_c_count: 0, avoid_count: 0, emotion_stance: "发酵" },
      };
      if (versionField === "null") fw.risk_version = null;
      if (versionField === "v2") fw.risk_version = 2;
      return makeTypedPanoramic(DAY1, {
        focus_watchlist: fw as unknown as HotmoneyReviewPayload["focus_watchlist"],
        noodle_warnings: {
          loss_summary: "",
          noodle_stats: { broken_count: 0, dt_count: 0, deep_retrace_count: 0, high_nuke_count: 0 },
          broken_boards: [], limit_downs_and_nukes: [], deep_retrace_traps: [],
        },
      });
    };

    const addSpy = vi.spyOn(api, "addResearchPool").mockResolvedValue([makePoolItem("601609.SH")]);
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

    for (const mode of ["omit", "null"] as const) {
      addSpy.mockClear();
      persistSpy.mockClear();
      const risk = evaluateReviewRisk(makeMixed(mode), { selectedDay: DAY1 });
      expect(risk.ready).toBe(false);
      expect(risk.hardBlocked.has("600199.SH")).toBe(true);
      expect(canWriteReviewSymbol(risk, "600199.SH")).toBe(false);

      let trigger!: (sym: string, name: string) => Promise<void>;
      const m = mountNode(client, <AdderHarness tradeDate={DAY1} risk={risk} onReady={(fn) => { trigger = fn; }} />);
      await act(async () => { await trigger("600199.SH", "硬禁股"); });
      expect(addSpy).not.toHaveBeenCalled();
      expect(persistSpy).not.toHaveBeenCalled();
      m.unmount();
    }

    // 对照：显式 risk_version=2 时硬禁股 0 请求，非硬禁股 1 POST + 1 PATCH
    addSpy.mockClear();
    persistSpy.mockClear();
    const v2Risk = evaluateReviewRisk(makeMixed("v2"), { selectedDay: DAY1 });
    expect(v2Risk.ready).toBe(true);
    expect(canWriteReviewSymbol(v2Risk, "600199.SH")).toBe(false);
    expect(canWriteReviewSymbol(v2Risk, "601609.SH")).toBe(true);
    let triggerV2!: (sym: string, name: string) => Promise<void>;
    mountNode(client, <AdderHarness tradeDate={DAY1} risk={v2Risk} onReady={(fn) => { triggerV2 = fn; }} />);
    await act(async () => { await triggerV2("600199.SH", "硬禁股"); });
    expect(addSpy).not.toHaveBeenCalled();
    await act(async () => { await triggerV2("601609.SH", "正常股"); });
    expect(addSpy).toHaveBeenCalledTimes(1);
    expect(persistSpy).toHaveBeenCalledTimes(1);
  });

  it("P1-02: SOPWizard 风险未知禁用移除按钮(0 PATCH)、带令牌演示会话拦截三入口并提示登录、就绪会员可移出硬禁股", async () => {
    const base = makeTypedPanoramic(DAY1);
    const dailyReviewSpy = vi.spyOn(api, "dailyReview");
    const editBookSpy = vi.spyOn(bookEdits, "editBook").mockResolvedValue(true);
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

    // 1. 非空旧计划 + riskReady=false -> 「移出明日计划」禁用且强制点击 0 PATCH
    act(() => {
      useTerminalStore.setState({
        bookBase: { owner: "u1", revision: 1, regime: "发酵", theme: "算力", picks: ["600199.SH"] },
        sopRegime: "发酵", sopTheme: "算力", sopPicks: ["600199.SH"],
      });
    });
    const m1 = mountNode(
      client,
      <SOPWizard tradeDate={DAY1} playScript={base.play_script} blocked={new Set(["600199.SH"])} riskReady={false} riskReason="未发布" />
    );
    const rmBtn = m1.container.findButtonByTitle("移出明日计划")!;
    expect(rmBtn).not.toBeNull();
    expect(rmBtn.disabled).toBe(true);
    await act(async () => { forceClickEl(rmBtn); await Promise.resolve(); });
    expect(persistSpy).not.toHaveBeenCalled();
    expect(editBookSpy).not.toHaveBeenCalled();
    m1.unmount();

    // 2. user-demo-trader + 非空令牌 + riskReady=true（含 bookBase=null 与非空旧计划）-> 均 0 请求且触发登录提示
    act(() => {
      useAuthStore.setState({
        authUser: { user_id: "user-demo-trader", username: "demo", role: "member", display_name: "演示账户" },
        accessToken: "demo-valid-token", generation: 2,
      });
      useTerminalStore.setState({ bookBase: null, sopPicks: ["600199.SH"] });
    });
    const mDemo = mountNode(
      client,
      <SOPWizard tradeDate={DAY1} playScript={base.play_script} blocked={new Set()} riskReady={true} />
    );
    await act(async () => {
      clickEl(mDemo.container.findButton("深度推演")!);
      clickEl(mDemo.container.findButton("保存明日计划")!);
      clickEl(mDemo.container.findButtonByTitle("移出明日计划")!);
      await Promise.resolve();
    });
    expect(dailyReviewSpy).not.toHaveBeenCalled();
    expect(editBookSpy).not.toHaveBeenCalled();
    expect(persistSpy).not.toHaveBeenCalled();
    expect(openGuestAuthGate).toHaveBeenCalledTimes(3);
    mDemo.unmount();

    // 3. 就绪合法会员：可正常移出硬禁股、可新增非硬禁股、拦截新增硬禁股
    act(() => {
      useAuthStore.setState({
        authUser: { user_id: "u1", username: "u1", role: "member", display_name: "普通会员" },
        accessToken: "tok-u1", generation: 3,
      });
      useTerminalStore.setState({
        bookBase: { owner: "u1", revision: 1, regime: "发酵", theme: "算力", picks: ["600199.SH"] },
        sopRegime: "发酵", sopTheme: "算力", sopPicks: ["600199.SH"],
      });
    });
    const mOk = mountNode(
      client,
      <SOPWizard tradeDate={DAY1} playScript={base.play_script} blocked={new Set(["600199.SH"])} riskReady={true} />
    );
    await act(async () => {
      clickEl(mOk.container.findButtonByTitle("移出明日计划")!);
      await Promise.resolve();
    });
    expect(persistSpy).toHaveBeenCalledWith("tok-u1", [], ["600199.SH"]);

    act(() => {
      useTerminalStore.setState({
        bookBase: { owner: "u1", revision: 2, regime: "发酵", theme: "算力", picks: [] },
        sopPicks: ["601609.SH"],
      });
    });
    await act(async () => {
      clickEl(mOk.container.findButton("保存明日计划")!);
      await Promise.resolve();
    });
    expect(editBookSpy).toHaveBeenCalledTimes(1);

    editBookSpy.mockClear();
    act(() => { useTerminalStore.setState({ sopPicks: ["600199.SH"] }); });
    await act(async () => {
      clickEl(mOk.container.findButton("保存明日计划")!);
      await Promise.resolve();
    });
    expect(editBookSpy).not.toHaveBeenCalled();
  });

  it("P1-03: 缺任意梯队数组的 READY 旧载荷四处共用完整不可用判定（0 +今日预案、0 写请求、海报不可用）；合法空数组对照正常", async () => {
    const base = makeTypedPanoramic(DAY1);
    const partialMissingA = makeTypedPanoramic(DAY1, {
      focus_watchlist: { ...base.focus_watchlist!, tier_a: undefined as unknown as [] },
    });
    const missingAllThree = makeTypedPanoramic(DAY1, {
      focus_watchlist: {
        ...base.focus_watchlist!,
        tier_a: undefined as unknown as [],
        tier_b: undefined as unknown as [],
        tier_c: undefined as unknown as [],
      },
    });
    const validEmpty = makeTypedPanoramic(DAY1, {
      focus_watchlist: { ...base.focus_watchlist!, tier_a: [], tier_b: [], tier_c: [] },
    });

    const addSpy = vi.spyOn(api, "addResearchPool");
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks");

    const capturePosterTexts = (p: HotmoneyReviewPayload) => {
      const texts: string[] = [];
      const ctxStub = new Proxy(
        {
          fillText: (t: string) => { texts.push(String(t)); },
          measureText: (s: string) => ({ width: s.length * 10 }),
          createLinearGradient: () => ({ addColorStop: () => {} }),
          createRadialGradient: () => ({ addColorStop: () => {} }),
        },
        { get: (t, k) => (k in t ? (t as Record<PropertyKey, unknown>)[k] : () => {}) }
      );
      vi.spyOn(document, "createElement").mockReturnValueOnce({ width: 0, height: 0, getContext: () => ctxStub } as unknown as HTMLElement);
      renderDailyReviewPoster(p, [], "midnight");
      return texts.join("\n");
    };

    for (const broken of [partialMissingA, missingAllThree]) {
      const risk = evaluateReviewRisk(broken, { selectedDay: DAY1 });
      expect(risk.ready).toBe(false);
      const html = renderToStaticMarkup(
        <QueryClientProvider client={client}>
          <ReviewOverviewFlow
            tradeDate={DAY1} selectedDay={DAY1} changing={false} historical={false} isAdmin={false}
            panoramic={broken} sopPicks={[]}
            onSelectDate={vi.fn()} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} onJumpTheme={vi.fn()}
          />
        </QueryClientProvider>
      );
      expect(html).toContain("收盘归档暂不可用");
      expect(html).not.toContain("盘后联合研判已完成");
      expect(html).not.toContain("+ 今日预案");

      let trigger!: (sym: string, name: string) => Promise<void>;
      const m = mountNode(client, <AdderHarness tradeDate={DAY1} risk={risk} onReady={(fn) => { trigger = fn; }} />);
      await act(async () => { await trigger("601609.SH", "测试股"); });
      m.unmount();
      expect(addSpy).not.toHaveBeenCalled();
      expect(persistSpy).not.toHaveBeenCalled();

      const posterText = capturePosterTexts(broken);
      expect(posterText).toContain("归档状态");
      expect(posterText).not.toContain("收盘记录");
    }

    // 对照：合法三梯队空数组 [] 仍保持 READY 且海报绘制正常收盘记录
    expect(evaluateReviewRisk(validEmpty, { selectedDay: DAY1 }).ready).toBe(true);
    const okPoster = capturePosterTexts(validEmpty);
    expect(okPoster).toContain("收盘记录");
  });

  it("P1-05: 同账号 401 静默续期后未切日完成计划保存、切日刷新 u1 真实缓存不污染 u2、真正换号至 u2 零污染", async () => {
    const readyRisk: RiskGuardState = { ready: true, reason: "", hardBlocked: new Set(), softWarnings: new Set() };
    const u1User = { user_id: "u1", username: "u1", role: "member", display_name: "一号" };
    const u2User = { user_id: "u2", username: "u2", role: "member", display_name: "二号" };

    for (const scenario of ["stay", "day-switch", "account-switch"] as const) {
      client.clear();
      pushToast.mockClear();
      useTerminalStore.setState({ sopPicks: [], researchPool: [] });
      useAuthStore.setState({ authUser: u1User, accessToken: "tok-u1-old", generation: 1 });
      client.setQueryData(marketQueryKeys.userBundle("u1"), { owner: "u1" });
      client.setQueryData(marketQueryKeys.userBundle("u2"), { owner: "u2" });

      let resolveRetry!: (res: Response) => void;
      const fetchCalls: string[] = [];
      vi.stubGlobal("fetch", vi.fn((url: string) => {
        fetchCalls.push(url);
        if (url.includes("/research-pool/add") && fetchCalls.filter((u) => u.includes("/research-pool/add")).length === 1) {
          return Promise.resolve(jsonResp({ detail: "expired" }, 401));
        }
        if (url.includes("/auth/refresh")) {
          return Promise.resolve(jsonResp({ user: u1User, access_token: "tok-u1-fresh" }, 200));
        }
        if (url.includes("/research-pool/add")) {
          return new Promise<Response>((resolve) => { resolveRetry = resolve; });
        }
        return Promise.resolve(jsonResp({}, 200));
      }));
      const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

      let trigger!: (sym: string, name: string) => Promise<void>;
      const mounted = mountNode(client, <AdderHarness tradeDate={DAY1} risk={readyRisk} onReady={(fn) => { trigger = fn; }} />);
      const pending = trigger("601609.SH", "金田股份");
      await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });

      if (scenario === "day-switch") {
        mounted.rerender(<AdderHarness tradeDate={DAY2} risk={readyRisk} onReady={(fn) => { trigger = fn; }} />);
      } else if (scenario === "account-switch") {
        act(() => { useAuthStore.setState({ authUser: u2User, accessToken: "tok-u2", generation: 2 }); });
      }

      await act(async () => {
        resolveRetry(jsonResp([makePoolItem("601609.SH")], 200));
        await pending;
      });

      const u1State = client.getQueryState(marketQueryKeys.userBundle("u1"));
      const u2State = client.getQueryState(marketQueryKeys.userBundle("u2"));
      expect(fetchCalls.length).toBe(3);

      if (scenario === "stay") {
        expect(persistSpy).toHaveBeenCalledTimes(1);
        expect(persistSpy).toHaveBeenCalledWith("tok-u1-fresh", ["601609.SH"]);
        expect(pushToast).toHaveBeenCalledWith(expect.objectContaining({ tone: "success" }));
        expect(useTerminalStore.getState().researchPool.some((x) => x.symbol === "601609.SH")).toBe(true);
        expect(u2State?.isInvalidated).toBe(false);
      } else if (scenario === "day-switch") {
        expect(persistSpy).not.toHaveBeenCalled();
        expect(pushToast).not.toHaveBeenCalled();
        expect(u1State?.isInvalidated).toBe(true);
        expect(u2State?.isInvalidated).toBe(false);
      } else {
        expect(persistSpy).not.toHaveBeenCalled();
        expect(pushToast).not.toHaveBeenCalled();
        expect(u1State?.isInvalidated).toBe(false);
        expect(u2State?.isInvalidated).toBe(false);
      }
      mounted.unmount();
    }
  });

  it("P1-06 + R3A Replay: 隐私开->关往返后旧在途请求永久作废(0 PATCH/0 Toast)，新点击正常写入；旧 REPLAY 不可用如实告警", async () => {
    const readyRisk: RiskGuardState = { ready: true, reason: "", hardBlocked: new Set(), softWarnings: new Set() };
    let resolveOld!: (rows: ResearchPoolItem[]) => void;
    const addSpy = vi.spyOn(api, "addResearchPool")
      .mockImplementationOnce(() => new Promise((r) => { resolveOld = r; }))
      .mockResolvedValueOnce([makePoolItem("601609.SH")]);
    const persistSpy = vi.spyOn(sopSync, "persistSopPicks").mockResolvedValue(true);

    let trigger!: (sym: string, name: string) => Promise<void>;
    const mounted = mountNode(client, <AdderHarness tradeDate={DAY1} risk={readyRisk} hidden={false} onReady={(fn) => { trigger = fn; }} />);
    const oldReq = trigger("601609.SH", "金田股份");
    mounted.rerender(<AdderHarness tradeDate={DAY1} risk={readyRisk} hidden={true} onReady={(fn) => { trigger = fn; }} />);
    mounted.rerender(<AdderHarness tradeDate={DAY1} risk={readyRisk} hidden={false} onReady={(fn) => { trigger = fn; }} />);

    await act(async () => {
      resolveOld([makePoolItem("601609.SH")]);
      await oldReq;
    });
    expect(persistSpy).not.toHaveBeenCalled();
    expect(pushToast).not.toHaveBeenCalled();

    // 恢复可见后新发起点击正常完成 1 POST + 1 PATCH + 1 Toast
    await act(async () => { await trigger("601609.SH", "金田股份"); });
    expect(addSpy).toHaveBeenCalledTimes(2);
    expect(persistSpy).toHaveBeenCalledTimes(1);
    expect(pushToast).toHaveBeenCalledWith(expect.objectContaining({ tone: "success" }));
    mounted.unmount();

    // R3A 契约同步：REPLAY 轮询返回 status=COMPLETED 但 result.risk_status=UNAVAILABLE
    vi.spyOn(tradingAgentApi, "adminGetAgentConfig").mockResolvedValue({
      llm: { fast_model: "", reasoning_model: "" },
      search: { enabled: true, bocha_configured: false, tavily_configured: false, status_label: "公开检索" },
      policy: { max_daily_auto_picks: 5, intraday_poll_minutes: 20 },
    } as Awaited<ReturnType<typeof tradingAgentApi.adminGetAgentConfig>>);
    vi.spyOn(tradingAgentApi, "adminTriggerSlot").mockResolvedValueOnce({
      slot_kind: "POSTMARKET_1730", run_id: "replay-old-v62", status: "QUEUED", kind: "REPLAY",
      asynchronous: true, reused: false, picks_count: null, offline_only: true, published_at: null, note: "",
    });
    vi.spyOn(reviewApi, "getFocusAiRunStatus").mockResolvedValueOnce({
      run_id: "replay-old-v62", trade_date: DAY1, kind: "REPLAY", status: "COMPLETED",
      offline_only: true, reused: false, picks_count: null, cutoff_at: "", published_at: null,
      note: "旧版规则归档已失效",
      result: { ...makeTypedPanoramic(DAY1).focus_watchlist!, risk_status: "UNAVAILABLE" },
    } as FocusProgress);

    const card = mountNode(client, <OpsAgentConfigCard pollIntervalMs={200} />);
    await act(async () => { await Promise.resolve(); });
    await act(async () => {
      clickEl(card.container.findButton("17:30 盘后精选与同步")!);
      await vi.advanceTimersByTimeAsync(300);
    });
    expect(card.container.textContent).toContain("历史离线回放归档不可用");
    expect(card.container.textContent).toContain("旧版规则归档已失效");
  });
});
