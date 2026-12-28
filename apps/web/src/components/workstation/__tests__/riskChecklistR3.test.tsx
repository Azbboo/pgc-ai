import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import type { IntelStockDossier } from "@/types/intel";

const authState = vi.hoisted(() => ({
  accessToken: "test-token" as string | null,
  authUser: { user_id: "u-r3", username: "r3", display_name: "R3", role: "trader" },
  generation: 1,
}));

const deskState = vi.hoisted(() => ({
  privacyMode: false,
  hideSymbols: false,
  hideResearch: false,
  klinePeriod: "day" as "day" | "week" | "month" | "intraday",
  klineRange: "1y" as const,
  klineAdjustMode: "qfq" as const,
}));

vi.mock("@/stores/useTerminalStore", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/stores/useTerminalStore")>();
  const useAuthStore = Object.assign(
    (sel?: (s: typeof authState) => unknown) => (sel ? sel(authState) : authState),
    { getState: () => authState, getInitialState: () => authState, subscribe: () => () => {} }
  );
  const useTerminalStore = Object.assign(
    (sel?: (s: typeof deskState) => unknown) => (sel ? sel(deskState) : deskState),
    { getState: () => deskState, getInitialState: () => deskState, subscribe: () => () => {} }
  );
  return { ...actual, useAuthStore, useTerminalStore };
});

import { StockRiskChecklistCard } from "../StockRiskChecklistCard";

function makeBaseFundamentals(overrides: Partial<StockFundamentalsResponse> = {}): StockFundamentalsResponse {
  return {
    symbol: "600519.SH",
    trade_date: "2026-12-18",
    as_of: null,
    is_st: false,
    is_suspended: false,
    suspend_reason: "",
    up_limit_price: null,
    down_limit_price: null,
    pe_ttm: 20.0,
    pb: 5.0,
    roe: 22.0,
    rev_yoy: 12.0,
    net_profit_yoy: 15.0,
    latest_forecast: null,
    recent_announcements: [],
    risk_alerts: [],
    source: "fundamental_snapshot",
    flow_5m: [],
    auction_ticks: [],
    chip_holders: null,
    capital_flow_5d: {
      days: [{ trade_date: "2026-12-18", main_net_yi: 1.2, margin_net_buy_yi: null, sanitized: true }],
      main_net_5d_yi: 1.2,
      margin_net_5d_yi: null,
      northbound_chg_5d: null,
      sanitized_days: 1,
      trade_date_latest: "2026-12-18",
    },
    risk_items: [
      { key: "st_suspend", label: "ST / 停牌", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "earnings_forecast", label: "业绩预告", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "announcements_30d", label: "近 30 日排雷公告", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "chip_holders", label: "股东户数筹码", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "pass", value_text: "主力 +1.20亿", detail_text: "含1日异常流已净化" },
      { key: "disclosure_window", label: "财报披露窗口", status: "unknown", value_text: "暂无", detail_text: "暂无" },
    ],
    latest_turnover_yi: 6.0,
    latest_turnover_date: "2026-12-18",
    ...overrides,
  };
}

const ANOM: NonNullable<IntelStockDossier["anomaly"]> = {
  trade_date: "2026-12-18",
  anomaly_type: "异动情景推演",
  dev_10d_pct: 10,
  dev_30d_pct: 18,
  room_to_trigger_pct: 70,
  risk_level: "SAFE",
  forecast_note: "充裕",
};

beforeEach(() => {
  vi.stubGlobal("React", React);
  deskState.klinePeriod = "day";
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("PGC-S64 O2 R3 frontend regressions (P1-4b & P1-7)", () => {
  it("keeps healthy main-force bar positive when only margin/northbound channel was sanitized (P1-4b)", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, "u-r3"), makeBaseFundamentals());
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={ANOM} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(html).toContain("已净化 1 日异常");
    expect(html).toContain('data-dir="pos"');
    expect(html).not.toContain('data-dir="muted"');
    expect(html).toContain("主力 +1.20亿");
    expect(html).not.toContain("异常流已净化置空");
  });

  it("prevents stale same-day 09:31 intraday 0.30亿 from overwriting fresher 11:00 day/backend 6.00亿 (P1-7)", () => {
    // Case A: stale 09:31 intraday (0.30亿) vs fresher 11:00 day chart (6.00亿) on same date 2026-12-18
    const qcA = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qcA.setQueryData(chartQuoteKey("u-r3", "600519.SH", "intraday", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "intraday",
      latest_trade_date: "2026-12-18",
      fetched_at: "2026-12-18 09:31:00",
      quote: { turnoverYi: 0.3, turnoverKnown: true },
    });
    qcA.setQueryData(chartQuoteKey("u-r3", "600519.SH", "day", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "day",
      latest_trade_date: "2026-12-18",
      fetched_at: "2026-12-18 11:00:00",
      quote: { turnoverYi: 6.0, turnoverKnown: true },
    });
    qcA.setQueryData(
      fundamentalsQueryKey("600519.SH", null, "u-r3"),
      makeBaseFundamentals({ latest_turnover_yi: 6.0, latest_turnover_date: "2026-12-18" })
    );
    const htmlA = renderToStaticMarkup(
      <QueryClientProvider client={qcA}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={ANOM} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(htmlA).toContain('data-risk-key="intraday_liquidity" data-risk-status="pass"');
    expect(htmlA).toContain("6.00亿");

    // Case B: stale 09:31 intraday (0.30亿) vs same-day backend (6.00亿), no day cache
    const qcB = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qcB.setQueryData(chartQuoteKey("u-r3", "600519.SH", "intraday", "1y", "qfq"), {
      symbol: "600519.SH",
      period: "intraday",
      latest_trade_date: "2026-12-18",
      fetched_at: "2026-12-18 09:31:00",
      quote: { turnoverYi: 0.3, turnoverKnown: true },
    });
    qcB.setQueryData(
      fundamentalsQueryKey("600519.SH", null, "u-r3"),
      makeBaseFundamentals({ latest_turnover_yi: 6.0, latest_turnover_date: "2026-12-18" })
    );
    const htmlB = renderToStaticMarkup(
      <QueryClientProvider client={qcB}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={ANOM} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    expect(htmlB).toContain('data-risk-key="intraday_liquidity" data-risk-status="pass"');
    expect(htmlB).toContain("6.00亿");
  });
});
