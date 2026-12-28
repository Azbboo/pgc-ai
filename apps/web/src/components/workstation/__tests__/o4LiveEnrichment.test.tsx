import fs from "node:fs";
import path from "node:path";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

(globalThis as unknown as { React: typeof React }).React = React;

const authState = vi.hoisted(() => ({
  accessToken: "o4-test-token" as string | null,
  authUser: { user_id: "u-o4", username: "o4tester", display_name: "O4Tester", role: "trader" } as {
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
  activeSymbol: "600519.SH",
}));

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
  return { ...actual, useAuthStore, useTerminalStore };
});

const SRC_ROOT = path.resolve(__dirname, "../../..");

async function requireModule<T = Record<string, unknown>>(relFromSrc: string): Promise<T> {
  const abs = path.resolve(SRC_ROOT, relFromSrc);
  expect(fs.existsSync(abs), `Expected module ${relFromSrc} to exist`).toBe(true);
  const relFromTest = path.relative(__dirname, abs).replace(/\\/g, "/");
  const spec = relFromTest.startsWith(".") ? relFromTest : `./${relFromTest}`;
  return (await import(/* @vite-ignore */ spec)) as T;
}

function renderWithQuery(client: QueryClient, node: React.ReactElement): string {
  return renderToStaticMarkup(React.createElement(QueryClientProvider, { client }, node));
}

function makeEnrichmentPayload(overrides: Record<string, unknown> = {}) {
  return {
    symbol: "600519.SH",
    as_of: null,
    is_historical: false,
    holders_status: "ok",
    qa_status: "ok",
    ex_rights_status: "ok",
    top10_holders: {
      status: "ok",
      report_date: "2026-09-30",
      announce_date: "2026-10-25",
      total_ratio_pct: 68.42,
      items: [
        {
          rank: 1,
          holder_name: "中央汇金资产管理有限责任公司",
          holder_type: "国有法人",
          hold_shares: 12000000,
          hold_ratio_pct: 12.34,
          change_label: "增持",
          tag: "state",
        },
        {
          rank: 2,
          holder_name: "易方达蓝筹精选混合基金",
          holder_type: "公募基金",
          hold_shares: 8500000,
          hold_ratio_pct: 6.78,
          change_label: "新进",
          tag: "institution",
        },
      ],
      note: null,
    },
    interactive_qa: {
      status: "ok",
      items: [
        {
          qa_id: "qa-1001",
          question: "公司四季度核心产品产能是否满产？",
          answer: "尊敬的投资者您好，目前公司核心产线订单充足，产能利用率维持高位运行。",
          question_time: "2026-12-26 10:00:00",
          answer_time: "2026-12-27 16:30:00",
          event_date: "2026-12-27",
          published_at: "2026-12-27 16:30:00",
        },
      ],
      note: null,
    },
    ex_rights: {
      status: "ok",
      items: [
        {
          ex_date: "2027-01-05",
          ann_date: "2026-12-20",
          cash_div_per_10: 25.0,
          bonus_per_10: 0,
          transfer_per_10: 0,
          rights_per_10: 0,
          plan_summary: "每10股派25元",
          days_from_ref: 8,
          phase: "upcoming",
        },
      ],
      note: null,
    },
    ...overrides,
  };
}

describe("O4 MeoZ Live Enrichment frontend components", () => {
  beforeEach(() => {
    authState.accessToken = "o4-test-token";
    authState.authUser = { user_id: "u-o4", username: "o4tester", display_name: "O4Tester", role: "trader" };
    deskState.privacyMode = false;
    deskState.hideSymbols = false;
    deskState.hideResearch = false;
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders StockExRightsStrip with countdown & plan and collapses when empty or privacy-masked", async () => {
    const apiMod = await requireModule<Record<string, (...a: unknown[]) => unknown>>("lib/liveEnrichmentApi.ts");
    const stripMod = await requireModule<{ StockExRightsStrip: React.ComponentType<{ symbol: string; asOfDay?: string | null }> }>(
      "components/workstation/StockExRightsStrip.tsx"
    );

    const qc = new QueryClient();
    qc.setQueryData(apiMod.stockEnrichmentQueryKey("600519.SH", null, "u-o4") as readonly unknown[], makeEnrichmentPayload());

    const html = renderWithQuery(qc, React.createElement(stripMod.StockExRightsStrip, { symbol: "600519.SH" }));
    expect(html).toContain("除权除息");
    expect(html).toContain("8天后除权");
    expect(html).toContain("每10股派25元");

    // Empty state collapses completely
    const qcEmpty = new QueryClient();
    qcEmpty.setQueryData(
      apiMod.stockEnrichmentQueryKey("600519.SH", null, "u-o4") as readonly unknown[],
      makeEnrichmentPayload({ ex_rights_status: "empty", ex_rights: { status: "empty", items: [], note: null } })
    );
    expect(renderWithQuery(qcEmpty, React.createElement(stripMod.StockExRightsStrip, { symbol: "600519.SH" }))).toBe("");

    // Privacy mask collapses completely
    deskState.hideSymbols = true;
    expect(renderWithQuery(qc, React.createElement(stripMod.StockExRightsStrip, { symbol: "600519.SH" }))).toBe("");
  });

  it("renders StockHoldersQaCard holders & Q&A tabs, historical degradation, and privacy isolation", async () => {
    const apiMod = await requireModule<Record<string, (...a: unknown[]) => unknown>>("lib/liveEnrichmentApi.ts");
    const cardMod = await requireModule<{
      StockHoldersQaCard: React.ComponentType<{
        symbol: string;
        stockName?: string;
        asOfDay?: string | null;
        initialTab?: "holders" | "qa";
      }>;
    }>("components/workstation/StockHoldersQaCard.tsx");

    // 1. Live Holders tab
    const qc = new QueryClient();
    qc.setQueryData(apiMod.stockEnrichmentQueryKey("600519.SH", null, "u-o4") as readonly unknown[], makeEnrichmentPayload());
    const holdersHtml = renderWithQuery(
      qc,
      React.createElement(cardMod.StockHoldersQaCard, { symbol: "600519.SH", initialTab: "holders" })
    );
    expect(holdersHtml).toContain("十大流通股东");
    expect(holdersHtml).toContain("中央汇金资产管理有限责任公司");
    expect(holdersHtml).toContain("国家队");
    expect(holdersHtml).toContain("增持");
    expect(holdersHtml).toContain("新进");
    expect(holdersHtml).toContain("68.42%");

    // 2. Live Q&A tab
    const qaHtml = renderWithQuery(
      qc,
      React.createElement(cardMod.StockHoldersQaCard, { symbol: "600519.SH", initialTab: "qa" })
    );
    expect(qaHtml).toContain("董秘互动易");
    expect(qaHtml).toContain("公司四季度核心产品产能是否满产？");
    expect(qaHtml).toContain("产能利用率维持高位运行");

    // 3. Historical degradation (never leaks future holders)
    const qcHist = new QueryClient();
    qcHist.setQueryData(
      apiMod.stockEnrichmentQueryKey("600519.SH", "2026-10-10", "u-o4") as readonly unknown[],
      makeEnrichmentPayload({
        as_of: "2026-10-10",
        is_historical: true,
        holders_status: "historical_unavailable",
        top10_holders: {
          status: "historical_unavailable",
          items: [],
          note: "该历史日期暂无已披露的十大流通股东快照",
        },
      })
    );
    const histHtml = renderWithQuery(
      qcHist,
      React.createElement(cardMod.StockHoldersQaCard, { symbol: "600519.SH", asOfDay: "2026-10-10" })
    );
    expect(histHtml).toContain("截止 2026-10-10");
    expect(histHtml).toContain("暂无已披露的十大流通股东快照");
    expect(histHtml).not.toContain("中央汇金");

    // 4. Privacy mask isolation (`hideResearch` / `hideSymbols`)
    deskState.hideResearch = true;
    const maskedHtml = renderWithQuery(
      qc,
      React.createElement(cardMod.StockHoldersQaCard, { symbol: "600519.SH", initialTab: "qa" })
    );
    expect(maskedHtml).toContain("隐私遮挡模式已开启");
    expect(maskedHtml).not.toContain("中央汇金");
    expect(maskedHtml).not.toContain("产能利用率");
  });

  it("renders EmotionMinuteCard real curve points and restrained empty state without fake curves", async () => {
    const apiMod = await requireModule<Record<string, (...a: unknown[]) => unknown>>("lib/liveEnrichmentApi.ts");
    const emoMod = await requireModule<{ EmotionMinuteCard: React.ComponentType<{ tradeDate?: string | null }> }>(
      "components/theme/EmotionMinuteCard.tsx"
    );

    // EmotionMinuteCard uses <path> for segmented curves
    const qc = new QueryClient();
    qc.setQueryData(apiMod.emotionMinuteQueryKey("2026-12-28", "u-o4") as readonly unknown[], {
      trade_date: "2026-12-28",
      count: 3,
      points: [
        { time: "09:30:00", score: 52.4, up_count: 2400, down_count: 2180, zt_count: 22, dt_count: 4 },
        { time: "09:31:00", score: 61.8, up_count: 3010, down_count: 1860, zt_count: 48, dt_count: 5 },
        { time: "09:32:00", score: 68.5, up_count: 3420, down_count: 1570, zt_count: 66, dt_count: 3 },
      ],
    });
    const html = renderWithQuery(qc, React.createElement(emoMod.EmotionMinuteCard, { tradeDate: "2026-12-28" }));
    expect(html).toContain("盘中情绪分时");
    expect(html).toContain("68.5");
    expect(html).toContain('data-series="score"');
    expect(html).not.toContain("NaN");

    // Empty state: zero chart paths, honest notice
    const qcEmpty = new QueryClient();
    qcEmpty.setQueryData(apiMod.emotionMinuteQueryKey("2026-12-28", "u-o4") as readonly unknown[], {
      trade_date: "2026-12-28",
      count: 0,
      points: [],
    });
    const emptyHtml = renderWithQuery(qcEmpty, React.createElement(emoMod.EmotionMinuteCard, { tradeDate: "2026-12-28" }));
    expect(emptyHtml).toContain("emotion-minute-empty");
    expect(emptyHtml).not.toContain("data-series=");
  });

  it("renders ThemeHotLiveStrip in live mode and hides live list in historical mode", async () => {
    const apiMod = await requireModule<Record<string, (...a: unknown[]) => unknown>>("lib/liveEnrichmentApi.ts");
    const stripMod = await requireModule<{
      ThemeHotLiveStrip: React.ComponentType<{
        day?: string | null;
        onSelectTheme: (name: string) => void;
        onOpenStock?: (sym: string) => void;
      }>;
    }>("components/theme/ThemeHotLiveStrip.tsx");

    const qc = new QueryClient();
    qc.setQueryData(apiMod.themeHotLiveQueryKey(null, "u-o4") as readonly unknown[], {
      as_of: null,
      is_historical: false,
      status: "ok",
      updated_at: "2026-12-28 10:30:00",
      items: [
        {
          rank: 1,
          theme_symbol: "801807k",
          theme_name: "商业航天",
          pct_chg: 4.18,
          lead_stock_symbol: "600118.SH",
          lead_stock_name: "中国卫星",
        },
      ],
    });

    const liveHtml = renderWithQuery(
      qc,
      React.createElement(stripMod.ThemeHotLiveStrip, { onSelectTheme: vi.fn(), onOpenStock: vi.fn() })
    );
    expect(liveHtml).toContain("盘中热榜");
    expect(liveHtml).toContain("商业航天");
    expect(liveHtml).toContain("+4.18%");
    expect(liveHtml).toContain("中国卫星");

    // Historical replay mode: hides live items and displays honest notice
    const histHtml = renderWithQuery(
      qc,
      React.createElement(stripMod.ThemeHotLiveStrip, { day: "2026-12-20", onSelectTheme: vi.fn() })
    );
    expect(histHtml).toContain("theme-hot-live-historical");
    expect(histHtml).toContain("仅实时盘中可用");
    expect(histHtml).not.toContain("商业航天");
  });
});
