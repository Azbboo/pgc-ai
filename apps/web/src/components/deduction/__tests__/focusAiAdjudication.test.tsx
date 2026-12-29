import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as reviewApiModule from "@/lib/reviewApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";
import type { DiffusionBranchNode, DiffusionParentNode } from "@/types/reviewDetails";
import * as reviewGuards from "../reviewGuards";
import { DiffusionBranchCard, DiffusionParentCard, DiffusionStockCard } from "../DiffusionCards";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("react", async (load) => ({
  ...await load<typeof import("react")>(),
  useSyncExternalStore: (_subscribe: unknown, read: () => unknown) => read(),
}));

const DAY = "2026-12-29";
const PREV_DAY = "2026-12-28";

function buildPayload(overrides: Record<string, unknown> = {}): HotmoneyReviewPayload {
  const base = {
    trade_date: DAY,
    quote_date: DAY,
    emotion_header: { stage_key: "ferment", stage_label: "主线发酵", temperature: 68, pulse_metrics: { max_board: 5 }, cycle_15d: [] },
    mainline_and_height: {
      mainlines: [{
        theme_symbol: "SUB_COMPUTE", theme_name: "算力硬件", rank: 1, tier_tag: "持续主线", trend_pos: "多头主升",
        pct_chg: 4.82, main_net_yi: 18.6, zt_count: 7, strength: 92, catalyst_reason: "算力资本开支指引超预期",
        battle_summary: "核心容量领涨", strength_source: "细分赛道", mainline_continuation: true,
        trend_evidence: {
          cum_5d_pct: null, cum_10d_pct: null, prior_9d_pct: null, net_5d_yi: null, top_days_5d: 4,
          evidence_text: "近十日记录不足", coverage_note: "近十日记录不足，未确认多头趋势。",
        },
        roles: [{
          symbol: "600101.SH", code: "600101", name: "算力中军", role: "容量中军", role_tone: "up",
          pct_chg: 6.2, amount_yi: 45, boards: 0, first_time: "", fd_amount_yi: 0, is_break: false, tag_note: "",
        }],
      }],
      height_battle: { space_dragons: [] },
    },
    capital_camps: {
      data_date: DAY, has_lhb_data: false, has_etf_flow: false, dominant_style: "", dominant_summary: "",
      camps: [], multi_day_accumulations: [], resonance_locks: [], sector_money_resonance: [], capital_traps: [],
    },
    focus_watchlist: {
      risk_version: 2,
      blocked_symbols: ["600199.SH", "600201.SH"],
      hard_blocked_symbols: ["600199.SH"],
      soft_warning_symbols: ["600201.SH"],
      ai_judge: {
        status: "COMPLETED", run_id: "run-20261229-01", kind: "AUTO", model_used: "收盘联合研判",
        note: "", stale: false, published_at: "2026-12-29T09:32:00Z",
        market_mainline_summary: "算力硬件主线持续领涨，聚焦前排核心承接。",
      },
      quota_policy: {
        A: 4, B: 4, C: 2, stage_key: "ferment", index_regime: "BULL", ban_1b_resonance_today: false,
        note: "观察上限为合力核心 4 只、趋势低吸 4 只、竞价弱转强 2 只。",
      },
      tier_a: [{
        symbol: "600101.SH", code: "600101", name: "算力中军", industry: "通信设备", close: 42.5, pct_chg: 6.2,
        tier: "A", badges: ["机构游资共振"], evidence: "算力硬件 · 机构与高可信游资净买 12500.0 万元。",
        watch_anchor: "明早 09:25 核对竞价承接，高开超过 5% 不追", risk_line: "跌破今日低点或五日线则放弃",
        mainline_tag: "算力硬件", ai_verdict: "PROMOTE", mainline_role: "容量中军",
        ai_reason: "机构与高可信游资共振加仓，核心承接稳固。", invalidation: "跌破 5 日线且放量转弱即放弃",
      }],
      tier_b: [{
        symbol: "600102.SH", code: "600102", name: "光模块核心", industry: "光通信", close: 31.8, pct_chg: 3.1,
        tier: "B", badges: ["主线中军"], evidence: "算力硬件 · 趋势回踩企稳。",
        watch_anchor: "回踩五日线看缩量企稳", risk_line: "放量跌破支撑放弃",
        mainline_tag: "算力硬件", ai_verdict: "KEEP", mainline_role: "产业链扩散",
        ai_reason: "主线趋势保持完好，具备补涨辨识度。", invalidation: "失守 10 日线则退出观察",
      }],
      tier_c: [{
        symbol: "600201.SH", code: "600201", name: "断板分歧标", industry: "算力", close: 19.6, pct_chg: 2.8,
        tier: "C", badges: ["主线分歧"], evidence: "算力硬件 · 盘中曾开板，次日竞价待核。",
        watch_anchor: "仅作次日 09:25 竞价 +1%~+4.5% 弱转强观察", risk_line: "竞价转弱低开即刻放弃",
        mainline_tag: "算力硬件", ai_verdict: "DEMOTE", mainline_role: "弹性先锋",
        ai_reason: "盘中分歧加大，下调至竞价核验观察。", invalidation: "竞价低开翻绿直接放弃",
      }],
      avoid_zone: [{
        symbol: "600199.SH", code: "600199", name: "硬禁跌停股", industry: "综合", close: 8.1, pct_chg: -10,
        tags: ["跌停核按钮"], reason: "封死跌停且散户席位集中接盘", risk_line: "明日禁止接力，等待风险解除。",
      }],
      rejected_items: [{
        symbol: "600399.SH", code: "600399", name: "蹭概念杂毛", mainline_tag: "算力硬件",
        ai_reason: "公告无实质算力业务落地，纯情绪跟风已降噪剔除。", ai_verdict: "REJECT",
      }],
      summary: {
        tier_a_count: 1, tier_b_count: 1, tier_c_count: 1, avoid_count: 1,
        emotion_stance: "发酵期聚焦主线，结合板块扩散决定仓位。",
        quota_note: "观察上限为合力核心 4 只、趋势低吸 4 只、竞价弱转强 2 只。",
      },
    },
    dragon_tiger: { data_date: DAY, has_seat_detail: false, summary_stats: { total_stocks: 0 }, active_traders: [], listed_stocks: [] },
    flow_map: { trade_date: DAY, summary: {}, capital_nodes: [], theme_nodes: [], stock_nodes: [], links: [] },
    noodle_warnings: {
      loss_summary: "",
      noodle_stats: { broken_count: 0, dt_count: 1, deep_retrace_count: 0, high_nuke_count: 1 },
      broken_boards: [],
      limit_downs_and_nukes: [{
        symbol: "600201.SH", code: "600201", name: "断板分歧标", industry: "算力",
        pct_chg: 2.8, amount_yi: 12, trap_reason: "高位断板剧烈震荡", risk_tag: "高标断板核",
      }],
      deep_retrace_traps: [],
    },
    play_script: {
      headline: "主线发酵", regime_preset: "发酵期", main_theme_line: "算力硬件", market_read: "主线资金聚焦",
      first_hand_plan: "紧盯核心", second_hand_plan: "看竞价承接", avoid_list_note: "远离跌停",
      anchors: [], full_review_text: "【2026-12-29 每日盘后实战简报】\n一、市场情绪\n二、主线方向",
    },
    ...overrides,
  };
  return base as unknown as HotmoneyReviewPayload;
}

const jsonResp = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let client: QueryClient;
const pushToast = vi.fn();
const onSelectStock = vi.fn();

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "review", pushToast });
  useAuthStore.setState({
    authUser: { user_id: "admin-1", username: "admin", role: "admin", display_name: "管理员" },
    accessToken: "admin-token",
  });
});

afterEach(() => {
  vi.useRealTimers();
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function textOf(nodes: React.ReactNode): string {
  return React.Children.toArray(nodes)
    .map((n) => (React.isValidElement<{ children?: React.ReactNode }>(n) ? textOf(n.props.children) : n == null || typeof n === "boolean" ? "" : String(n)))
    .join("");
}

function renderOverview(opts: {
  payload?: HotmoneyReviewPayload;
  historical?: boolean;
  isAdmin?: boolean;
  selectedDay?: string;
  changing?: boolean;
} = {}) {
  const payload = opts.payload ?? buildPayload();
  const spy = vi.spyOn(React, "createElement");
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ReviewOverviewFlow
        tradeDate={payload.trade_date}
        selectedDay={opts.selectedDay ?? payload.trade_date}
        changing={opts.changing ?? false}
        isAdmin={opts.isAdmin ?? false}
        historical={opts.historical ?? false}
        panoramic={payload}
        sopPicks={[]}
        onSelectDate={vi.fn()}
        onSelectStock={onSelectStock}
        onAddToPlan={vi.fn()}
        onJumpTheme={vi.fn()}
      />
    </QueryClientProvider>
  );
  const buttons = spy.mock.calls.filter(([tag]) => tag === "button");
  spy.mockRestore();
  expect(html).not.toMatch(/NaN|undefined|Infinity|\[object Object\]/);
  const findButton = (label: string) => buttons.find(([, , ...children]) => textOf(children).includes(label));
  return { html, buttons, findButton };
}

describe("PGC-S66D 复盘关注池联判、风控分层与扩散空值回归", () => {
  it("risk_version >= 2 严格拆分硬禁与软警，旧版无 risk_version 保守按硬禁回退", () => {
    const payload = buildPayload();
    const hard = reviewGuards.blockedSymbols(payload);
    expect(hard.has("600199.SH")).toBe(true);
    expect(hard.has("600201.SH")).toBe(false);

    const softFn = (reviewGuards as Record<string, unknown>).softWarningSymbols as ((d: HotmoneyReviewPayload) => Set<string>) | undefined;
    expect(typeof softFn).toBe("function");
    expect(softFn!(payload).has("600201.SH")).toBe(true);
    expect(softFn!(payload).has("600199.SH")).toBe(false);

    // 同一标的若同时出现在硬禁与软警，硬禁绝对优先
    const overlap = buildPayload({
      focus_watchlist: { ...payload.focus_watchlist, hard_blocked_symbols: ["600199.SH", "600201.SH"], soft_warning_symbols: ["600201.SH"] },
    });
    expect(reviewGuards.blockedSymbols(overlap).has("600201.SH")).toBe(true);
    expect(softFn!(overlap).has("600201.SH")).toBe(false);

    // 旧快照缺少 risk_version：保守将 blocked_symbols 全部按硬禁拦截
    const legacy = buildPayload({
      focus_watchlist: {
        ...payload.focus_watchlist,
        risk_version: undefined, hard_blocked_symbols: undefined, soft_warning_symbols: undefined,
        blocked_symbols: ["600199.SH", "600201.SH"],
      },
    });
    expect(reviewGuards.blockedSymbols(legacy).has("600201.SH")).toBe(true);
    expect(reviewGuards.blockedSymbols(legacy).has("600199.SH")).toBe(true);
    expect(softFn!(legacy).size).toBe(0);

    const { html } = renderOverview({ payload });
    const tierC = html.split('aria-label="C 竞价弱转强"')[1].split("</section>")[0];
    expect(tierC).toContain("断板分歧标");
    expect(tierC).toContain("断板风险提示 · 切勿盲追");
    expect(tierC).toContain("+ 今日预案");
    const avoid = html.split('aria-label="避雷区"')[1].split("</section>")[0];
    expect(avoid).toContain("硬禁跌停股");
    expect(avoid).not.toContain("+ 今日预案");
  });

  it("FocusAiJudgeBar 完整渲染完成/降级/预算熔断/待定格状态，并精准控制管理员重判权限", () => {
    const completed = renderOverview({ isAdmin: false });
    expect(completed.html).toContain("盘后联合研判已完成");
    expect(completed.html).toContain("收盘联合研判");
    expect(completed.html).toContain("17:32 定格");
    expect(completed.html).toContain("算力硬件主线持续领涨，聚焦前排核心承接。");
    expect(completed.html).toContain("保留 1 · 提权 1 · 降级 1 · 剔除 1");
    expect(completed.findButton("重新研判")).toBeUndefined();

    const adminLatest = renderOverview({ isAdmin: true, historical: false, selectedDay: DAY, changing: false });
    expect((adminLatest.findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(false);

    const adminHistorical = renderOverview({ isAdmin: true, historical: true, selectedDay: DAY });
    expect((adminHistorical.findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(true);

    const mismatch = renderOverview({ isAdmin: true, historical: false, selectedDay: PREV_DAY, changing: true });
    expect((mismatch.findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(true);

    const baseFocus = buildPayload().focus_watchlist!;
    const degraded = renderOverview({ payload: buildPayload({ focus_watchlist: { ...baseFocus, ai_judge: { status: "DEGRADED", note: "研判内容未通过核验" } } }) });
    expect(degraded.html).toContain("当前展示量化规则基准视图");
    expect(degraded.html).toContain("研判内容未通过核验");

    const capped = renderOverview({ payload: buildPayload({ focus_watchlist: { ...baseFocus, ai_judge: { status: "BUDGET_CAPPED", note: "当日额度已用完" } } }) });
    expect(capped.html).toContain("当日研判额度已达上限");
    expect(capped.html).toContain("当前展示量化规则基准视图");

    const unpublished = renderOverview({ payload: buildPayload({ focus_watchlist: { ...baseFocus, ai_judge: undefined } }) });
    expect(unpublished.html).toContain("待盘后定格");
    expect(unpublished.html).toContain("量化规则基准视图");
  });

  it("管理员触发 202 重判并轮询至终态刷新查询，切日/卸载中止轮询绝不污染新状态", async () => {
    vi.useFakeTimers();
    const invalidateSpy = vi.spyOn(client, "invalidateQueries").mockResolvedValue(undefined);
    const runStub = { run_id: "run-poll-01", trade_date: DAY, kind: "MANUAL", offline_only: false, cutoff_at: "2026-12-29T09:30:00Z", published_at: null, note: "" };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResp({ ...runStub, status: "QUEUED" }, 202))
      .mockResolvedValueOnce(jsonResp({ ...runStub, status: "RUNNING" }, 200))
      .mockResolvedValueOnce(jsonResp({ ...runStub, status: "COMPLETED", published_at: "2026-12-29T09:35:00Z" }, 200));
    vi.stubGlobal("fetch", fetchMock);

    const view = renderOverview({ isAdmin: true, historical: false, selectedDay: DAY });
    const clickPromise = (view.findButton("重新研判")![1] as { onClick: () => Promise<void> }).onClick();
    await vi.advanceTimersByTimeAsync(2100);
    await vi.advanceTimersByTimeAsync(2100);
    await clickPromise;

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [postUrl, postInit] = fetchMock.mock.calls[0];
    expect(postUrl).toMatch(/\/api\/v1\/review\/focus-watchlist\/ai-judge$/);
    expect(postInit.method).toBe("POST");
    expect(JSON.parse(postInit.body).trade_date).toBe(DAY);
    expect(JSON.parse(postInit.body).client_request_id).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(fetchMock.mock.calls[1][0]).toMatch(/\/api\/v1\/review\/focus-watchlist\/ai-judge\/run-poll-01$/);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ["review", "cycle", DAY] });
    expect(pushToast).toHaveBeenCalledWith(expect.objectContaining({
      description: "仅更新复盘关注池，不影响历史账本与已发精选", tone: "success",
    }));

    const runLoop = (reviewApiModule as Record<string, unknown>).runFocusAiRejudgeLoop as
      | ((opts: { tradeDate: string; getToken: () => string; signal: AbortSignal; pollIntervalMs: number }) => Promise<unknown>)
      | undefined;
    expect(typeof runLoop).toBe("function");

    const abortFetch = vi.fn().mockResolvedValueOnce(jsonResp({ ...runStub, run_id: "run-abort-02", status: "QUEUED" }, 202));
    vi.stubGlobal("fetch", abortFetch);
    const ac = new AbortController();
    const caught = runLoop!({ tradeDate: DAY, getToken: () => "admin-token", signal: ac.signal, pollIntervalMs: 2000 }).catch((e: Error) => e);
    await vi.advanceTimersByTimeAsync(100);
    ac.abort();
    const err = await caught;
    expect(err).toBeInstanceOf(Error);
    expect((err as Error).name).toBe("AbortError");
    await vi.advanceTimersByTimeAsync(5000);
    expect(abortFetch).toHaveBeenCalledTimes(1);
  });

  it("3+1 关注池展示主线标签、裁决徽章、折叠只读剔除审计区、主升延续及空池诚实纪律提示", () => {
    const { html } = renderOverview();
    for (const token of [
      "主升延续", "高纯赛道", "重点提权", "核验保留", "审慎降级", "容量中军",
      "机构与高可信游资共振加仓，核心承接稳固。", "失效位：跌破 5 日线且放量转弱即放弃",
    ]) {
      expect(html).toContain(token);
    }

    const rejectedMatch = html.match(/<details[^>]*aria-label="已剔除降噪审计区"[^>]*>[\s\S]*?<\/details>/);
    expect(rejectedMatch).not.toBeNull();
    expect(rejectedMatch![0]).not.toMatch(/<details[^>]*\bopen\b/);
    expect(rejectedMatch![0]).toContain("蹭概念杂毛");
    expect(rejectedMatch![0]).toContain("公告无实质算力业务落地，纯情绪跟风已降噪剔除。");
    expect(rejectedMatch![0]).toContain("看详情");
    expect(rejectedMatch![0]).not.toMatch(/\+ 今日预案|>推演<|\+计划/);

    const emptyView = renderOverview({
      payload: buildPayload({
        focus_watchlist: {
          ...buildPayload().focus_watchlist,
          tier_a: [], tier_b: [], tier_c: [], rejected_items: [],
          summary: { tier_a_count: 0, tier_b_count: 0, tier_c_count: 0, avoid_count: 1, emotion_stance: "退潮期严控仓位。" },
        },
      }),
    });
    expect(emptyView.html).toContain("今日无满足主线与风控门槛的次日关注标的，严守空仓纪律");
  });

  it("ReviewOverviewFlow 与 DiffusionCards 对可空 5d/10d 覆盖率诚实渲染 —（零 0% 或 NaN）", () => {
    const { html } = renderOverview();
    expect(html).toContain('近5日 <b class="text-ink2">—</b>');
    expect(html).toContain('近10日 <b class="text-ink2">—</b>');

    const parent: DiffusionParentNode = {
      id: "par_1", theme_symbol: "SUB_1", label: "算力硬件", tier_tag: "主线发酵", trend_pos: "震荡整理",
      pct_chg: 3.25, cum_5d_pct: null, cum_10d_pct: null, net_5d_yi: null,
      coverage_note: "近十日记录不足，未确认多头趋势。", zt_count: 4, catalyst_reason: "催化验证中",
    };
    const branch: DiffusionBranchNode = {
      id: "br_1", parent_id: "par_1", parent_name: "算力硬件", theme_symbol: "BR_1", label: "液冷散热",
      stage_key: "LURKING", stage_label: "低位潜伏", stage_tone: "optic", stage_hint: "待放量确认",
      pct_chg: 1.5, cum_5d_pct: null, lag_vs_parent_5d: null, main_net_yi: 2.1, zt_count: 1,
      overlap_count: 5, chain_matched: true, relevance_score: 70,
    };

    const singleHtml = renderToStaticMarkup(
      <DiffusionParentCard parent={parent} branchCount={2} singleParentMode={true} lensDesc="相对滞涨"
        dimmed={false} registerNode={vi.fn()} onFocusParent={vi.fn()} onHover={vi.fn()} />
    );
    expect(singleHtml).toMatch(/近 5 日累计[\s\S]*?>—</);
    expect(singleHtml).toMatch(/近 10 日累计[\s\S]*?>—</);
    expect(singleHtml).not.toMatch(/0\.00%|NaN|>--</);

    const branchHtml = renderToStaticMarkup(
      <DiffusionBranchCard branch={branch} poolCount={3} isLocked={false} dimmed={false}
        registerNode={vi.fn()} onToggleLock={vi.fn()} onHover={vi.fn()} />
    );
    expect(branchHtml).toMatch(/5日 <b[^>]*>—<\/b>/);
    expect(branchHtml).toContain("5日覆盖 —");
    expect(branchHtml).not.toMatch(/基本同步|NaN|>--</);

    const stockHtml = renderToStaticMarkup(
      <DiffusionStockCard
        stock={{
          cardId: "stk_1", branchIds: ["br_1"], parentIds: ["par_1"], symbol: "600101.SH", code: "600101",
          name: "算力中军", role: "低位潜伏", role_type: "LURK", price: 20, pct_chg: 2.1,
          cum_5d_pct: null, vol_mult_5d: null, ma5_dev_pct: null, amount_yi: 12.5, boards: 0, reason: "回踩均线企稳",
        }}
        inPlan={false} dimmed={false} registerNode={vi.fn()} onClickStock={vi.fn()} onAddToPlan={vi.fn()} onHover={vi.fn()}
      />
    );
    expect(stockHtml).toContain("5日 —");
    expect(stockHtml).toContain("量比 —");
    expect(stockHtml).toContain("5日线 —");
    expect(stockHtml).not.toMatch(/5日 \+2\.10%|NaN|5日 --|5日线 --/);
  });

  it.each(["privacyMode", "hideSymbols", "hideResearch"] as const)(
    "隐私遮挡 %s 对关注池、裁决理由、失效位、剔除审计区、重判按钮与剪贴板 100% 拦截",
    async (flag) => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      const send = vi.fn();
      vi.stubGlobal("navigator", { clipboard: { writeText } });
      vi.stubGlobal("fetch", send);

      const before = renderOverview({ isAdmin: true });
      expect(before.html).toContain("算力中军");
      expect(before.html).toContain("蹭概念杂毛");
      expect(before.html).toContain("重新研判");

      useTerminalStore.setState({ [flag]: true });
      await (before.findButton("一键复制简报")![1] as { onClick: () => Promise<void> }).onClick();
      await (before.findButton("重新研判")![1] as { onClick: () => Promise<void> }).onClick();
      expect(writeText).not.toHaveBeenCalled();
      expect(send).not.toHaveBeenCalled();

      const masked = renderOverview({ isAdmin: true });
      expect(masked.html).not.toMatch(
        /算力中军|光模块核心|断板分歧标|蹭概念杂毛|600101|600399|机构与高可信游资共振加仓|跌破 5 日线且放量转弱|公告无实质算力业务落地|重新研判|已剔除降噪审计区/
      );
      expect(masked.findButton("重新研判")).toBeUndefined();
    }
  );

  it("一键复制纯文本简报包含联合研判摘要、3+1 裁决理由与已剔除审计", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const view = renderOverview();
    await (view.findButton("一键复制简报")![1] as { onClick: () => Promise<void> }).onClick();
    expect(writeText).toHaveBeenCalledTimes(1);
    const copied = writeText.mock.calls[0][0] as string;
    expect(copied).toContain("盘后联合研判与 3+1 补充依据");
    expect(copied).toContain("算力硬件主线持续领涨，聚焦前排核心承接。");
    expect(copied).toContain("算力中军（600101）【重点提权】");
    expect(copied).toContain("跌破 5 日线且放量转弱即放弃");
    expect(copied).toContain("蹭概念杂毛（600399）");
  });
});
