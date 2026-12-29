import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";
import type { DiffusionBranchNode, DiffusionParentNode } from "@/types/reviewDetails";
import * as reviewGuards from "../reviewGuards";
import { DiffusionBranchCard, DiffusionParentCard, DiffusionStockCard } from "../DiffusionCards";
import { ReviewOverviewFlow } from "../ReviewOverviewFlow";
import { makeTypedPanoramic } from "./reviewDomHarness";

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
  const payload = opts.payload ?? makeTypedPanoramic(DAY);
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

describe("PGC-S66D 复盘关注池联判、风控分层、时间口径与可空契约回归", () => {
  it("P0-05: risk_status 严格区分 READY 与 UNAVAILABLE，v2 硬软分层与旧版保守回退成立", () => {
    const payload = makeTypedPanoramic(DAY);
    const evalFn = (reviewGuards as Record<string, unknown>).evaluateReviewRisk as
      | ((d?: HotmoneyReviewPayload | null, o?: { selectedDay?: string }) => { ready: boolean; reason: string; hardBlocked: Set<string>; softWarnings: Set<string> })
      | undefined;
    expect(typeof evalFn).toBe("function");

    const ready = evalFn!(payload, { selectedDay: DAY });
    expect(ready.ready).toBe(true);
    expect(ready.hardBlocked.has("600199.SH")).toBe(true);
    expect(ready.hardBlocked.has("600201.SH")).toBe(false);
    expect(ready.softWarnings.has("600201.SH")).toBe(true);

    const unavail = evalFn!(
      makeTypedPanoramic(DAY, {
        focus_watchlist: {
          ...payload.focus_watchlist!,
          risk_status: "UNAVAILABLE",
          hard_blocked_symbols: [],
          soft_warning_symbols: [],
          blocked_symbols: [],
          ai_judge: { status: "NOT_PUBLISHED", model_invoked: false, cutoff_at: "2026-12-29T09:30:00Z" },
        },
      }),
      { selectedDay: DAY }
    );
    expect(unavail.ready).toBe(false);
    expect(unavail.reason).toContain("尚未发布");

    const legacyFocus: Record<string, unknown> = {
      ...payload.focus_watchlist!,
      risk_status: undefined,
      risk_version: undefined,
      hard_blocked_symbols: undefined,
      soft_warning_symbols: undefined,
      blocked_symbols: ["600199.SH", "600201.SH"],
    };
    const legacy = makeTypedPanoramic(DAY, {
      focus_watchlist: legacyFocus as unknown as HotmoneyReviewPayload["focus_watchlist"],
    });
    expect(reviewGuards.blockedSymbols(legacy).has("600201.SH")).toBe(true);
    const legacyRisk = evalFn!(legacy, { selectedDay: DAY });
    expect(legacyRisk.ready).toBe(false);
    expect(legacyRisk.hardBlocked.has("600201.SH")).toBe(true);
  });

  it("P1-04: 回撤跌停区准确区分跌停重挫与高标断板回落，绝不误标非跌停为跌停重挫", () => {
    const { html } = renderOverview();
    const riskSection = html.split("当日回撤与跌停")[1];
    expect(riskSection).toContain("硬禁跌停股");
    expect(riskSection).toContain("跌停重挫");
    expect(riskSection).toContain("断板分歧标");
    expect(riskSection).toContain("高标断板回落");
    const brokenIdx = riskSection.indexOf("断板分歧标");
    const brokenSlice = riskSection.slice(brokenIdx, brokenIdx + 240);
    expect(brokenSlice).not.toContain("跌停重挫");
  });

  it("P1-10: 分离观测/截止与发布时间，严禁把 19:00 发布标成定格，严格区分四态空池文案", () => {
    // 1. 17:25 观测 / 17:30 截止 / 19:00 手动晚发
    const latePub = renderOverview({ isAdmin: false });
    expect(latePub.html).toContain("盘后联合研判已完成");
    expect(latePub.html).toContain("观测 17:25");
    expect(latePub.html).toContain("截止 17:30");
    expect(latePub.html).toContain("发布 19:00");
    expect(latePub.html).not.toContain("19:00 定格");
    expect(latePub.findButton("重新研判")).toBeUndefined();

    // 管理员权限与历史/切日禁用校验
    expect((renderOverview({ isAdmin: true }).findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(false);
    expect((renderOverview({ isAdmin: true, historical: true }).findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(true);
    expect((renderOverview({ isAdmin: true, selectedDay: PREV_DAY, changing: true }).findButton("重新研判")![1] as { disabled?: boolean }).disabled).toBe(true);

    const baseFocus = makeTypedPanoramic(DAY).focus_watchlist!;

    // 2. NOT_PUBLISHED / UNAVAILABLE / UNARCHIVED：绝不显示「严守空仓纪律」
    for (const status of ["NOT_PUBLISHED", "UNAVAILABLE", "UNARCHIVED"] as const) {
      const view = renderOverview({
        payload: makeTypedPanoramic(DAY, {
          focus_watchlist: {
            ...baseFocus,
            risk_status: "UNAVAILABLE",
            tier_a: [], tier_b: [], tier_c: [], rejected_items: [],
            ai_judge: { status, model_invoked: false, cutoff_at: "2026-12-29T09:30:00Z", note: "收盘资料尚未核齐" },
          },
        }),
      });
      expect(view.html).not.toContain("严守空仓纪律");
      expect(view.html).not.toContain("盘后联合研判已完成");
    }

    // 3. 有效发布且 model_invoked === false 的规则空池：绝不写「联合研判已完成」
    const quantEmpty = renderOverview({
      payload: makeTypedPanoramic(DAY, {
        focus_watchlist: {
          ...baseFocus,
          risk_status: "READY",
          tier_a: [], tier_b: [], tier_c: [], rejected_items: [],
          ai_judge: {
            status: "COMPLETED",
            model_invoked: false,
            observed_at: "2026-12-29T09:25:00Z",
            cutoff_at: "2026-12-29T09:30:00Z",
            published_at: "2026-12-29T09:31:00Z",
          },
        },
      }),
    });
    expect(quantEmpty.html).toContain("量化规则筛选完成");
    expect(quantEmpty.html).toContain("严守空仓纪律");
    expect(quantEmpty.html).not.toContain("盘后联合研判已完成");

    // 4. model_invoked === true 且候选全部被剔除
    const allRejected = renderOverview({
      payload: makeTypedPanoramic(DAY, {
        focus_watchlist: {
          ...baseFocus,
          risk_status: "READY",
          tier_a: [], tier_b: [], tier_c: [],
          ai_judge: {
            status: "COMPLETED",
            model_invoked: true,
            empty_reason: "MODEL_ALL_REJECTED",
            candidate_count: 1,
            rejected_count: 1,
            observed_at: "2026-12-29T09:25:00Z",
            cutoff_at: "2026-12-29T09:30:00Z",
            published_at: "2026-12-29T09:32:00Z",
          },
        },
      }),
    });
    expect(allRejected.html).toContain("联合研判完成 · 候选全部降噪剔除，严守空仓纪律");
  });

  it("P1-09: ReviewOverviewFlow 与 DiffusionCards 严格区分 null(—)、真零(0.00%/0.0亿)与负值", () => {
    // 1. null -> —
    const nullView = renderOverview();
    expect(nullView.html).toContain('近5日 <b class="text-ink2">—</b>');
    expect(nullView.html).toContain('近10日 <b class="text-ink2">—</b>');

    // 2. 真零 0 与负值 -3.25 / -1.5
    const base = makeTypedPanoramic(DAY);
    const zeroNegView = renderOverview({
      payload: makeTypedPanoramic(DAY, {
        mainline_and_height: {
          ...base.mainline_and_height,
          mainlines: [
            {
              ...base.mainline_and_height.mainlines[0],
              main_net_yi: 0,
              trend_evidence: {
                cum_5d_pct: 0, cum_10d_pct: -3.25, prior_9d_pct: -3.25,
                net_5d_yi: -1.5, top_days_5d: 1, evidence_text: "",
              },
            },
          ],
        },
      }),
    });
    expect(zeroNegView.html).toContain("近5日 <b class=\"text-ink2\">0.00%</b>");
    expect(zeroNegView.html).toContain("近10日 <b class=\"text-down\">-3.25%</b>");
    expect(zeroNegView.html).toContain("净流 <b class=\"text-ink2\">0.0亿</b>");

    // 3. DiffusionCards 覆盖 null、真零与负值净流
    const parent: DiffusionParentNode = {
      id: "par_1", theme_symbol: "SUB_1", label: "算力硬件", tier_tag: "主线发酵", trend_pos: "震荡整理",
      pct_chg: 0, cum_5d_pct: null, cum_10d_pct: -2.4, net_5d_yi: null,
      coverage_note: "近十日记录不足", zt_count: 2, catalyst_reason: "催化验证中",
    };
    const branchNull: DiffusionBranchNode = {
      id: "br_1", parent_id: "par_1", parent_name: "算力硬件", theme_symbol: "BR_1", label: "液冷散热",
      stage_key: "LURKING", stage_label: "低位潜伏", stage_tone: "optic", stage_hint: "待放量确认",
      pct_chg: 1.5, cum_5d_pct: null, lag_vs_parent_5d: null, main_net_yi: null,
      coverage_note: "分支五日样本不足", zt_count: 1, overlap_count: 5, chain_matched: true, relevance_score: 70,
    };
    const branchNeg: DiffusionBranchNode = {
      ...branchNull, id: "br_2", cum_5d_pct: 0, lag_vs_parent_5d: 2.0, main_net_yi: -1.8, coverage_note: undefined,
    };

    const pHtml = renderToStaticMarkup(
      <DiffusionParentCard parent={parent} branchCount={2} singleParentMode={true} lensDesc="相对滞涨"
        dimmed={false} registerNode={vi.fn()} onFocusParent={vi.fn()} onHover={vi.fn()} />
    );
    expect(pHtml).toMatch(/近 5 日累计[\s\S]*?>—</);
    expect(pHtml).toContain("-2.40%");

    const bNullHtml = renderToStaticMarkup(
      <DiffusionBranchCard branch={branchNull} poolCount={3} isLocked={false} dimmed={false}
        registerNode={vi.fn()} onToggleLock={vi.fn()} onHover={vi.fn()} />
    );
    expect(bNullHtml).toMatch(/5日 <b[^>]*>—<\/b>/);
    expect(bNullHtml).toMatch(/净流 <b[^>]*>—<\/b>/);
    expect(bNullHtml).toContain("分支五日样本不足");

    const bNegHtml = renderToStaticMarkup(
      <DiffusionBranchCard branch={branchNeg} poolCount={3} isLocked={false} dimmed={false}
        registerNode={vi.fn()} onToggleLock={vi.fn()} onHover={vi.fn()} />
    );
    expect(bNegHtml).toContain("0.00%");
    expect(bNegHtml).toContain("-1.8亿");

    const sHtml = renderToStaticMarkup(
      <DiffusionStockCard
        stock={{
          cardId: "stk_1", branchIds: ["br_1"], parentIds: ["par_1"], symbol: "600101.SH", code: "600101",
          name: "算力中军", role: "低位潜伏", role_type: "LURK", price: 20, pct_chg: 2.1,
          cum_5d_pct: null, vol_mult_5d: null, ma5_dev_pct: null, amount_yi: 12.5, boards: 0, reason: "回踩均线企稳",
        }}
        inPlan={false} dimmed={false} registerNode={vi.fn()} onClickStock={vi.fn()} onAddToPlan={vi.fn()} onHover={vi.fn()}
      />
    );
    expect(sHtml).toContain("5日 —");
    expect(sHtml).toContain("量比 —");
    expect(sHtml).toContain("5日线 —");
  });

  it.each(["privacyMode", "hideSymbols", "hideResearch"] as const)(
    "隐私遮挡 %s 对关注池、裁决理由、失效位、剔除审计区、重判按钮与剪贴板 100% 拦截",
    async (flag) => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      const send = vi.fn();
      vi.stubGlobal("navigator", { clipboard: { writeText } });
      vi.stubGlobal("fetch", send);

      const before = renderOverview({ isAdmin: true });
      useTerminalStore.setState({ [flag]: true });
      await (before.findButton("一键复制简报")![1] as { onClick: () => Promise<void> }).onClick();
      await (before.findButton("重新研判")![1] as { onClick: () => Promise<void> }).onClick();
      expect(writeText).not.toHaveBeenCalled();
      expect(send).not.toHaveBeenCalled();

      const masked = renderOverview({ isAdmin: true });
      expect(masked.html).not.toMatch(/算力中军|蹭概念杂毛|600101|600399|重新研判|已剔除降噪审计区/);
      expect(masked.findButton("重新研判")).toBeUndefined();
    }
  );
});
