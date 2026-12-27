import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { ApiError } from "@/lib/httpClient";
import { chartQuoteKey } from "@/lib/klineHelpers";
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
  klinePeriod: "day" as "day" | "week" | "month" | "intraday",
  klineRange: "1y" as const,
  klineAdjustMode: "qfq" as const,
  rightTab: "intel" as "copilot" | "intel" | "radar" | "rules",
  activeSymbol: "300750.SZ",
  lockedCopilotSymbol: null as string | null,
  recentSymbols: [] as Array<{ symbol: string; name: string }>,
  watchlistItems: [] as Array<{ symbol: string; name: string }>,
  researchPool: [] as Array<{ symbol: string; name: string }>,
  rollingDays: [{ iso: "2026-12-18" }],
  agentMessages: [] as Array<{ id: string; symbol?: string; role: string; content: string; sessionId?: string }>,
  setRightTab: vi.fn((tab: "copilot" | "intel" | "radar" | "rules") => {
    deskState.rightTab = tab;
  }),
  appendAgentMessage: vi.fn((msg: { id: string; symbol?: string; role: string; content: string }) => {
    deskState.agentMessages.push(msg);
  }),
  updateAgentMessage: vi.fn(),
  pushToast: vi.fn(),
}));

const streamDiagnosisMock = vi.hoisted(() => vi.fn(() => new Promise<void>(() => {})));

vi.mock("@/stores/useTerminalStore", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/stores/useTerminalStore")>();
  const useAuthStore = Object.assign(
    (sel?: (s: typeof authState) => unknown) => (sel ? sel(authState) : authState),
    { getState: () => authState, getInitialState: () => authState, subscribe: () => () => {} }
  );
  const useTerminalStore = Object.assign(
    (sel?: (s: typeof deskState) => unknown) => (sel ? sel(deskState) : deskState),
    {
      getState: () => deskState,
      getInitialState: () => deskState,
      setState: (patch: Partial<typeof deskState>) => Object.assign(deskState, patch),
      subscribe: () => () => {},
    }
  );
  const rtState = { sentinelPushes: [], ruleAlerts: [], pushSentinel: vi.fn() };
  const useRealtimeTickStore = Object.assign(
    (sel?: (s: typeof rtState) => unknown) => (sel ? sel(rtState) : rtState),
    { getState: () => rtState, getInitialState: () => rtState, subscribe: () => () => {} }
  );
  return { ...actual, useAuthStore, useTerminalStore, useRealtimeTickStore };
});

vi.mock("../copilotStream", () => ({ streamDiagnosis: streamDiagnosisMock }));
vi.mock("@/components/advisor/useChatModels", () => ({
  useChatModels: () => ({ modelId: "auto", models: [], setModelId: () => {} }),
}));
vi.mock("@/hooks/useAuthRedirect", () => ({ useGuestAuthGate: () => vi.fn() }));
vi.mock("@/components/shared/QuickStockNotes", () => ({ QuickStockNotes: () => null }));
vi.mock("../MainlineDetail", () => ({ MainlineAssistant: () => null }));
vi.mock("../CopilotConversation", () => ({ CopilotConversation: () => null }));
vi.mock("../StockKolReviewsCard", () => ({ StockKolReviewsCard: () => null }));
vi.mock("../StockIntelSeats", () => ({ StockIntelSeats: () => null }));

import { buildDeepRiskPrompt, buildPreTradeRiskChecklist } from "../riskChecklistModel";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";
import { RightCopilotPane } from "../RightCopilotPane";

function makeFundamentals(overrides: Partial<StockFundamentalsResponse> = {}): StockFundamentalsResponse {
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
    latest_turnover_date: "2026-12-18",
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
  deskState.klinePeriod = "day";
  deskState.rightTab = "intel";
  deskState.activeSymbol = "300750.SZ";
  deskState.lockedCopilotSymbol = null;
  deskState.agentMessages = [];
  deskState.setRightTab.mockClear();
  deskState.appendAgentMessage.mockClear();
  streamDiagnosisMock.mockClear();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("buildPreTradeRiskChecklist", () => {
  it("builds exact 8 passing checks and preserves true 0 turnover without fallback overwrite (P1-7)", () => {
    const ok = buildPreTradeRiskChecklist(makeFundamentals(), { turnoverYi: 31.5 }, SAFE_ANOMALY);
    expect(ok.items).toHaveLength(8);
    expect(ok.counts).toEqual({ danger: 0, warn: 0, pass: 8, unknown: 0 });

    const zeroDay = buildPreTradeRiskChecklist(makeFundamentals({ latest_turnover_yi: 6.0 }), { turnoverYi: 0 }, SAFE_ANOMALY);
    const liq = zeroDay.items.find((i) => i.key === "intraday_liquidity")!;
    expect(liq.status).toBe("danger");
    expect(liq.value_text).toBe("0.00亿");
  });

  it("marks all 8 items unknown when absent and builds concise prompt", () => {
    const empty = buildPreTradeRiskChecklist(null, null, null);
    expect(empty.counts).toEqual({ danger: 0, warn: 0, pass: 0, unknown: 8 });
    expect(empty.summaryText).toBe("待补充数据");
    const prompt = buildDeepRiskPrompt("测试股份", "600519.SH", empty);
    expect(prompt.length).toBeLessThanOrEqual(360);
  });
});

describe("StockRiskChecklistCard historical, weekly, 401, demo & lock-handoff guards", () => {
  it("ignores weekly chart aggregated volume and enforces date-aware turnover across day and intraday (P1-7)", () => {
    deskState.klinePeriod = "week";
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(chartQuoteKey("u-test", "600519.SH", "week", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "week",
      latest_trade_date: "2026-12-18",
      quote: { turnoverYi: 4.0, turnoverKnown: true },
    });
    qc.setQueryData(
      fundamentalsQueryKey("600519.SH", null, "u-test"),
      makeFundamentals({ latest_turnover_yi: 0.8, latest_turnover_date: "2026-12-18" })
    );
    const htmlWeek = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAFE_ANOMALY} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(htmlWeek).toContain('data-risk-key="intraday_liquidity" data-risk-status="danger"');
    expect(htmlWeek).toContain("0.80亿");

    // Stale day chart (12-17: 6.0亿) MUST NOT overwrite newer backend (12-18: 0.0亿)
    deskState.klinePeriod = "day";
    const qcStale = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qcStale.setQueryData(chartQuoteKey("u-test", "600519.SH", "day", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "day",
      latest_trade_date: "2026-12-17",
      quote: { turnoverYi: 6.0, turnoverKnown: true },
    });
    qcStale.setQueryData(
      fundamentalsQueryKey("600519.SH", null, "u-test"),
      makeFundamentals({ latest_turnover_yi: 0, latest_turnover_date: "2026-12-18" })
    );
    const htmlStale = renderToStaticMarkup(
      <QueryClientProvider client={qcStale}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAFE_ANOMALY} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(htmlStale).toContain('data-risk-key="intraday_liquidity" data-risk-status="danger"');
    expect(htmlStale).toContain("0.00亿");

    // Switching to intraday when day/intraday cache has newer 12-18 (0.0亿) MUST NOT fall back to older 12-17 (6.0亿)
    deskState.klinePeriod = "intraday";
    const qcIntra = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qcIntra.setQueryData(chartQuoteKey("u-test", "600519.SH", "day", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "day",
      latest_trade_date: "2026-12-18",
      quote: { turnoverYi: 0, turnoverKnown: true },
    });
    qcIntra.setQueryData(
      fundamentalsQueryKey("600519.SH", null, "u-test"),
      makeFundamentals({ latest_turnover_yi: 6.0, latest_turnover_date: "2026-12-17" })
    );
    const htmlIntra = renderToStaticMarkup(
      <QueryClientProvider client={qcIntra}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAFE_ANOMALY} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(htmlIntra).toContain('data-risk-key="intraday_liquidity" data-risk-status="danger"');
    expect(htmlIntra).toContain("0.00亿");
  });

  it("isolates historical asOfDay from live chart turnover and mismatched-date live anomaly (P0-3)", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(chartQuoteKey("u-test", "600519.SH", "day", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "day",
      quote: { turnoverYi: 25.0, turnoverKnown: true },
    });
    qc.setQueryData(
      fundamentalsQueryKey("600519.SH", "2026-12-10", "u-test"),
      makeFundamentals({ as_of: "2026-12-10", latest_turnover_yi: 0.65 })
    );
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard
          symbol="600519.SH"
          stockName="贵州茅台"
          asOfDay="2026-12-10"
          anomaly={SAFE_ANOMALY}
          onAskDeepCheck={() => {}}
        />
      </QueryClientProvider>
    );
    expect(html).toContain('data-risk-key="intraday_liquidity" data-risk-status="danger"');
    expect(html).toContain("0.65亿");
    expect(html).toContain('data-risk-key="regulatory_anomaly" data-risk-status="unknown"');
  });

  it("blocks CTA for read-only demo account even with token and on 401 with stale token (P1-8)", async () => {
    authState.authUser = { user_id: "user-demo-trader", username: "demo", display_name: "Demo", role: "trader" };
    authState.accessToken = "demo-token";
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const ask = vi.fn();
    const htmlDemo = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAFE_ANOMALY} onAskDeepCheck={ask} />
      </QueryClientProvider>
    );
    expect(htmlDemo).toMatch(/data-testid="risk-checklist-ask-ai"[^>]*disabled=""/);

    // Authenticated member with stale token + 401 error
    authState.authUser = { user_id: "u-test", username: "tester", display_name: "Tester", role: "trader" };
    authState.accessToken = "stale-token";
    await qc
      .fetchQuery({
        queryKey: fundamentalsQueryKey("600519.SH", null, "u-test"),
        queryFn: () => Promise.reject(new ApiError("请先登录账号", 401)),
        retry: false,
      })
      .catch(() => {});
    const html401 = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAFE_ANOMALY} onAskDeepCheck={ask} />
      </QueryClientProvider>
    );
    expect(html401).toContain("登录解锁完整排雷与筹码/资金体检");
    expect(html401).toMatch(/data-testid="risk-checklist-ask-ai"[^>]*disabled=""/);
    expect(ask).not.toHaveBeenCalled();
  });

  it("unlocks locked copilot A when triggering deep risk check on stock B without aborting B stream (P1-9)", () => {
    deskState.lockedCopilotSymbol = "600410.SH";
    deskState.activeSymbol = "300750.SZ";
    deskState.rightTab = "intel";
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["stock-dossier", "300750.SZ", "u-test", false], {
      symbol: "300750.SZ",
      code: "300750",
      name: "宁德时代",
      industry: "锂电",
      price: 248.6,
      quote_day: "2026-12-18",
      pct_chg: 2.1,
      boards: 0,
      popularity: { trade_date: "2026-12-18", best_rank: 5, rank_change: 1, entries: [] },
      crowding: { signal_code: "NEUTRAL", signal_label: "正常", crowd_score: 40, tone: "gold", verdict_text: "正常" },
      anomaly: SAFE_ANOMALY,
      lhb: { latest: null, history: [], buy_seats: [], sell_seats: [] },
      catalysts: [],
      related_clips: [],
    });
    qc.setQueryData(
      fundamentalsQueryKey("300750.SZ", null, "u-test"),
      makeFundamentals({ symbol: "300750.SZ" })
    );

    const spy = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    const askBtn = spy.mock.calls.find(
      ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === "risk-checklist-ask-ai"
    );
    expect(askBtn).toBeTruthy();
    (askBtn![1] as { onClick: () => void }).onClick();

    // Copilot lock switched off A -> stays on B, tab switches to copilot, stream targets B and is not aborted
    expect(deskState.lockedCopilotSymbol).toBeNull();
    expect(deskState.rightTab).toBe("copilot");
    expect(streamDiagnosisMock).toHaveBeenCalledTimes(1);
    const [reqBody, , signal] = streamDiagnosisMock.mock.calls[0] as unknown as [
      { symbol: string },
      string,
      AbortSignal,
    ];
    expect(reqBody.symbol).toBe("300750.SZ");
    expect(signal.aborted).toBe(false);
    expect(deskState.agentMessages.some((m) => m.symbol === "300750.SZ" && m.role === "user")).toBe(true);
  });

  it("threads historical asOfDay from TodayPlanDetailPane into StockIntelTab (P0-3)", async () => {
    const fs = await import("node:fs");
    const path = await import("node:path");
    const detailSrc = fs.readFileSync(
      path.resolve(__dirname, "../../plan/TodayPlanDetailPane.tsx"),
      "utf8"
    );
    expect(detailSrc).toContain("<StockIntelTab symbol={symbol} asOfDay={asOfDay}");
  });
});
