import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  fundamentalsQueryKey,
  type StockFundamentalsResponse,
} from "@/lib/fundamentalsApi";
import { ApiError } from "@/lib/httpClient";
import type { IntelStockDossier } from "@/types/intel";

const authState = vi.hoisted(() => ({
  accessToken: "test-token" as string | null,
  authUser: { user_id: "u-test", username: "tester", display_name: "Tester", role: "trader" } as {
    user_id: string;
    username: string;
    display_name: string;
    role: string;
  } | null,
  generation: 1,
}));

const deskState = vi.hoisted(() => ({
  privacyMode: false,
  hideSymbols: false,
  hideResearch: false,
  klinePeriod: "day" as const,
  klineRange: "1y" as const,
  klineAdjustMode: "qfq" as const,
}));

vi.mock("@/stores/useTerminalStore", () => {
  const useAuthStore = Object.assign(
    (sel?: (s: typeof authState) => unknown) => (sel ? sel(authState) : authState),
    { getState: () => authState, getInitialState: () => authState, subscribe: () => () => {} }
  );
  const useTerminalStore = Object.assign(
    (sel?: (s: typeof deskState) => unknown) => (sel ? sel(deskState) : deskState),
    { getState: () => deskState, getInitialState: () => deskState, subscribe: () => () => {} }
  );
  return { useAuthStore, useTerminalStore };
});

import { buildDeepRiskPrompt, buildPreTradeRiskChecklist } from "../riskChecklistModel";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";

function makeFundamentals(
  overrides: Partial<StockFundamentalsResponse> = {}
): StockFundamentalsResponse {
  return {
    symbol: "600519.SH",
    trade_date: "2026-12-18",
    as_of: null,
    is_st: false,
    is_suspended: false,
    suspend_reason: "",
    up_limit_price: null,
    down_limit_price: null,
    pe_ttm: 22.1,
    pb: 6.4,
    roe: 24.5,
    rev_yoy: 15.2,
    net_profit_yoy: 18.8,
    latest_forecast: { ann_date: "2026-12-10", type: "预增", p_change_min: 20, p_change_max: 35, summary: "" },
    recent_announcements: [],
    risk_alerts: [],
    source: "fundamental_snapshot",
    flow_5m: [],
    auction_ticks: [],
    chip_holders: {
      as_of_date: "2026-12-18",
      holder_num: 142800,
      holder_num_chg_pct: -6.4,
      next_disclosure_date: "2027-01-15",
      disclosure_days_left: 28,
      report_period: "2026Q3",
      source: "fundamental_snapshot",
    },
    capital_flow_5d: {
      days: [
        { trade_date: "2026-12-14", main_net_yi: 0.45, sanitized: false },
        { trade_date: "2026-12-15", main_net_yi: 0.3, sanitized: false },
        { trade_date: "2026-12-16", main_net_yi: -0.1, sanitized: false },
        { trade_date: "2026-12-17", main_net_yi: 0.65, sanitized: false },
        { trade_date: "2026-12-18", main_net_yi: 0.8, sanitized: false },
      ],
      main_net_5d_yi: 2.1,
      margin_net_5d_yi: 0.8,
      northbound_chg_5d: 0.95,
      sanitized_days: 0,
      trade_date_latest: "2026-12-18",
    },
    risk_items: [
      { key: "st_suspend", label: "ST / 停牌", status: "pass", value_text: "正常交易", detail_text: "非ST" },
      { key: "earnings_forecast", label: "业绩预告", status: "pass", value_text: "预增 +20%~+35%", detail_text: "盈利增长" },
      { key: "announcements_30d", label: "近 30 日排雷公告", status: "pass", value_text: "无异常", detail_text: "无排雷公告" },
      { key: "chip_holders", label: "股东户数筹码", status: "pass", value_text: "14.28万户 · -6.4%", detail_text: "筹码集中" },
      { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "pass", value_text: "主力 +2.10亿", detail_text: "三路净流入" },
      { key: "disclosure_window", label: "财报披露窗口", status: "pass", value_text: "剩 28 天", detail_text: "距披露较远" },
    ],
    latest_turnover_yi: 31.5,
    ...overrides,
  };
}

const SAFE_ANOMALY: NonNullable<IntelStockDossier["anomaly"]> = {
  trade_date: "2026-12-18",
  anomaly_type: "异动情景推演",
  dev_10d_pct: 18.2,
  dev_30d_pct: 32.5,
  room_to_trigger_pct: 68.4,
  risk_level: "SAFE",
  forecast_note: "10日偏离 18.2% / 30日偏离 32.5%，距红线余量 68.4%。",
};

beforeEach(() => {
  vi.stubGlobal("React", React);
  authState.accessToken = "test-token";
  authState.authUser = { user_id: "u-test", username: "tester", display_name: "Tester", role: "trader" };
  deskState.privacyMode = false;
  deskState.hideSymbols = false;
  deskState.hideResearch = false;
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("buildPreTradeRiskChecklist", () => {
  it("builds exact 8 passing checks for healthy stock with liquidity & anomaly", () => {
    const res = buildPreTradeRiskChecklist(makeFundamentals(), { turnoverYi: 31.5 }, SAFE_ANOMALY);
    expect(res.items).toHaveLength(8);
    expect(res.items.map((i) => i.key)).toEqual([
      "st_suspend",
      "earnings_forecast",
      "announcements_30d",
      "regulatory_anomaly",
      "intraday_liquidity",
      "chip_holders",
      "capital_flow_5d",
      "disclosure_window",
    ]);
    expect(res.counts).toEqual({ danger: 0, warn: 0, pass: 8, unknown: 0 });
    expect(res.overallLevel).toBe("pass");
    expect(res.summaryText).toBe("0 项高危 · 0 项留意 · 8 项通过");
  });

  it("never fakes pass on missing data and marks all 8 items unknown when absent", () => {
    const res = buildPreTradeRiskChecklist(null, null, null);
    expect(res.items).toHaveLength(8);
    expect(res.counts).toEqual({ danger: 0, warn: 0, pass: 0, unknown: 8 });
    expect(res.overallLevel).toBe("unknown");
    expect(res.summaryText).toBe("待补充数据");
    expect(res.items.every((i) => i.status === "unknown" && i.value_text === "暂无")).toBe(true);
  });

  it("classifies liquidity & anomaly thresholds and builds concise deep-risk prompt", () => {
    const dangerFund = makeFundamentals({
      recent_announcements: [
        { date: "2026-12-17", title: "控股股东拟减持不超过3%股份的提示性公告" },
        { date: "2026-12-12", title: "关于收到交易所监管问询函的公告" },
      ],
      risk_items: [
        { key: "st_suspend", label: "ST / 停牌", status: "danger", value_text: "风险警示(ST)", detail_text: "ST" },
        { key: "earnings_forecast", label: "业绩预告", status: "danger", value_text: "首亏 -120%", detail_text: "亏损" },
        { key: "announcements_30d", label: "近 30 日排雷公告", status: "danger", value_text: "1 条高危", detail_text: "减持" },
        { key: "chip_holders", label: "股东户数筹码", status: "warn", value_text: "5.20万户 · +4.2%", detail_text: "略增" },
        { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "danger", value_text: "主力 -1.80亿", detail_text: "流出" },
        { key: "disclosure_window", label: "财报披露窗口", status: "danger", value_text: "剩 2 天", detail_text: "高危" },
      ],
    });
    const dangerAnom: NonNullable<IntelStockDossier["anomaly"]> = {
      ...SAFE_ANOMALY,
      risk_level: "DANGER",
      room_to_trigger_pct: 6.2,
    };
    const res = buildPreTradeRiskChecklist(dangerFund, { turnoverYi: 0.72 }, dangerAnom);
    expect(res.counts).toEqual({ danger: 7, warn: 1, pass: 0, unknown: 0 });
    expect(res.announcements.map((a) => a.severity)).toEqual(["danger", "warn"]);
    const prompt = buildDeepRiskPrompt("测试股份", "600519.SH", res);
    expect(prompt).toContain("高危项");
    expect(prompt).toContain("留意项");
    expect(prompt.length).toBeLessThanOrEqual(360);
  });
});

describe("StockRiskChecklistCard rendering, 401 & privacy guards", () => {
  it("renders all 8 items, 5d flow bars, announcement toggle & active deep-risk CTA", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const data = makeFundamentals({
      recent_announcements: [{ date: "2026-12-17", title: "控股股东减持计划提示公告" }],
      capital_flow_5d: {
        days: [
          { trade_date: "2026-12-14", main_net_yi: 0.45, sanitized: false },
          { trade_date: "2026-12-15", main_net_yi: null, sanitized: true },
        ],
        main_net_5d_yi: 0.45,
        margin_net_5d_yi: null,
        northbound_chg_5d: null,
        sanitized_days: 1,
        trade_date_latest: "2026-12-15",
      },
    });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, "u-test"), data);

    const ask = vi.fn();
    const spy = vi.spyOn(React, "createElement");
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard
          symbol="600519.SH"
          stockName="贵州茅台"
          anomaly={SAFE_ANOMALY}
          onAskDeepCheck={ask}
        />
      </QueryClientProvider>
    );
    expect(html).toContain("交易前 8 项风控体检");
    expect(html).toContain("带入 AI 深度排雷");
    expect(html).toContain("近 30 日公告明细（1 条）");
    expect(html).toContain("已净化 1 日异常");
    expect(html).toContain('data-dir="muted"');
    expect(html).not.toMatch(/NaN|Infinity|undefined|\[object Object\]/);
    expect((html.match(/data-risk-key="/g) ?? []).length).toBe(8);
    expect(html).not.toMatch(/data-testid="risk-checklist-ask-ai"[^>]*disabled=/);

    const askBtn = spy.mock.calls.find(
      ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === "risk-checklist-ask-ai"
    );
    expect(askBtn).toBeTruthy();
    (askBtn![1] as { onClick: () => void }).onClick();
    expect(ask).toHaveBeenCalledTimes(1);
    expect(ask.mock.calls[0][0]).toContain("贵州茅台");
  });

  it("shows honest login prompt on 401 and disables CTA in privacy mode", async () => {
    deskState.hideSymbols = true;
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await qc
      .fetchQuery({
        queryKey: fundamentalsQueryKey("600519.SH", null, null),
        queryFn: () => Promise.reject(new ApiError("请先登录账号", 401)),
        retry: false,
      })
      .catch(() => {});

    const ask = vi.fn();
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard
          symbol="600519.SH"
          stockName="贵州茅台"
          anomaly={SAFE_ANOMALY}
          onAskDeepCheck={ask}
        />
      </QueryClientProvider>
    );
    expect(html).toContain("登录解锁完整排雷与筹码/资金体检");
    expect(html).toMatch(/data-testid="risk-checklist-ask-ai"[^>]*disabled=""/);
    expect(ask).not.toHaveBeenCalled();
  });
});
