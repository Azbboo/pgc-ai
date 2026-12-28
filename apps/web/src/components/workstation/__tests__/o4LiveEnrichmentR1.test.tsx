import fs from "node:fs";
import path from "node:path";
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  emotionMinuteQueryKey,
  stockEnrichmentQueryKey,
  themeHotLiveQueryKey,
} from "@/lib/liveEnrichmentApi";
import { EmotionMinuteCard } from "@/components/theme/EmotionMinuteCard";
import { ThemeHotLiveStrip } from "@/components/theme/ThemeHotLiveStrip";
import { StockExRightsStrip } from "@/components/workstation/StockExRightsStrip";
import { StockHoldersQaCard } from "@/components/workstation/StockHoldersQaCard";

(globalThis as unknown as { React: typeof React }).React = React;

const authState = vi.hoisted(() => ({
  accessToken: "o4-r1-token" as string | null,
  authUser: { user_id: "u-r1", username: "r1user", display_name: "R1", role: "trader" } as {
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

function renderWithQuery(client: QueryClient, node: React.ReactElement): string {
  return renderToStaticMarkup(React.createElement(QueryClientProvider, { client }, node));
}

describe("O4 R1 frontend regressions (P0-01/P0-04 and P1-09..P1-13)", () => {
  beforeEach(() => {
    authState.accessToken = "o4-r1-token";
    authState.authUser = { user_id: "u-r1", username: "r1user", display_name: "R1", role: "trader" };
    deskState.privacyMode = false;
    deskState.hideSymbols = false;
    deskState.hideResearch = false;
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("P0-01 & P0-04: EmotionMinuteCard blocks guest rendering and rejects mismatched trade_date", () => {
    authState.accessToken = null;
    authState.authUser = null;
    const qcGuest = new QueryClient();
    const guestHtml = renderWithQuery(qcGuest, React.createElement(EmotionMinuteCard, { tradeDate: "2026-11-13" }));
    expect(guestHtml).toContain("emotion-minute-guest");
    expect(guestHtml).not.toContain("data-series=");

    // Logged in, but cached response is for 2026-11-16 while requesting 2026-11-13 -> MUST NOT draw!
    authState.accessToken = "o4-r1-token";
    authState.authUser = { user_id: "u-r1", username: "r1user", display_name: "R1", role: "trader" };
    const qcMismatch = new QueryClient();
    const key = emotionMinuteQueryKey("2026-11-13", "u-r1") as readonly unknown[];
    qcMismatch.setQueryData(key, {
      trade_date: "2026-11-16",
      count: 2,
      points: [
        { time: "09:30:00", score: 66.7, up_count: 2000, down_count: 1000, zt_count: 30, dt_count: 2 },
        { time: "09:31:00", score: 68.1, up_count: 2100, down_count: 980, zt_count: 32, dt_count: 2 },
      ],
    });
    const mismatchHtml = renderWithQuery(
      qcMismatch,
      React.createElement(EmotionMinuteCard, { tradeDate: "2026-11-13" })
    );
    expect(mismatchHtml).toContain("emotion-minute-empty");
    expect(mismatchHtml).not.toContain("66.7");
    expect(mismatchHtml).not.toContain("data-series=");
  });

  it("P1-09: ThemeHotLiveStrip displays stale indicator & date; ThemeRadarWorkstation wires live refresh", () => {
    const qc = new QueryClient();
    qc.setQueryData(themeHotLiveQueryKey(null, "u-r1") as readonly unknown[], {
      as_of: null,
      is_historical: false,
      status: "ok",
      data_date: "2026-12-28",
      updated_at: "2026-12-28 09:45:00",
      is_stale: true,
      age_seconds: 2100,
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
    const html = renderWithQuery(
      qc,
      React.createElement(ThemeHotLiveStrip, { onSelectTheme: vi.fn(), onOpenStock: vi.fn() })
    );
    expect(html).toContain("theme-hot-live-stale");
    expect(html).toContain("已延迟");
    expect(html).toContain("theme-hot-live-date");

    const wsSrc = fs.readFileSync(
      path.resolve(__dirname, "../../theme/ThemeRadarWorkstation.tsx"),
      "utf-8"
    );
    expect(wsSrc).toContain("tradeDate={day || undefined}");
    expect(wsSrc).toContain('invalidateQueries({ queryKey: ["market", "themes-hot-live"] })');
    expect(wsSrc).toContain('invalidateQueries({ queryKey: ["market", "emotion-minute"] })');
  });

  it("P1-10: EmotionMinuteCard renders single point as dot only (zero full-width line) and breaks gaps", () => {
    const qcSingle = new QueryClient();
    qcSingle.setQueryData(emotionMinuteQueryKey("2026-11-13", "u-r1") as readonly unknown[], {
      trade_date: "2026-11-13",
      count: 1,
      points: [{ time: "09:30:00", score: null, up_count: 2000, down_count: null, zt_count: 15, dt_count: 0 }],
    });
    const singleHtml = renderWithQuery(
      qcSingle,
      React.createElement(EmotionMinuteCard, { tradeDate: "2026-11-13" })
    );
    expect(singleHtml).toContain("<circle");
    expect(singleHtml).not.toContain("data-series=");
    expect(singleHtml).not.toContain("<polyline");
    expect(singleHtml).not.toContain("NaN");
    expect(singleHtml).toContain("emotion-minute-date");

    // Gap between 09:31 and 09:40 must produce 2 separate <path> segments per series
    const qcGap = new QueryClient();
    qcGap.setQueryData(emotionMinuteQueryKey("2026-11-13", "u-r1") as readonly unknown[], {
      trade_date: "2026-11-13",
      count: 4,
      points: [
        { time: "09:30:00", score: 50, up_count: 2500, down_count: 2500, zt_count: 10, dt_count: 2 },
        { time: "09:31:00", score: 52, up_count: 2600, down_count: 2400, zt_count: 12, dt_count: 2 },
        { time: "09:40:00", score: 60, up_count: 3000, down_count: 2000, zt_count: 25, dt_count: 1 },
        { time: "09:41:00", score: 62, up_count: 3100, down_count: 1900, zt_count: 28, dt_count: 1 },
      ],
    });
    const gapHtml = renderWithQuery(
      qcGap,
      React.createElement(EmotionMinuteCard, { tradeDate: "2026-11-13" })
    );
    const pathMatches = gapHtml.match(/data-series=/g) ?? [];
    expect(pathMatches.length).toBe(6); // 3 series x 2 disconnected segments
  });

  it("P1-11: ThemeHotLiveStrip and EmotionMinuteCard honor all 3 privacy flags even with cached data", () => {
    const qc = new QueryClient();
    qc.setQueryData(themeHotLiveQueryKey(null, "u-r1") as readonly unknown[], {
      status: "ok",
      items: [
        {
          rank: 1,
          theme_symbol: "801807k",
          theme_name: "机密题材",
          pct_chg: 5.0,
          lead_stock_symbol: "600118.SH",
          lead_stock_name: "机密领涨股",
        },
      ],
    });
    qc.setQueryData(emotionMinuteQueryKey(null, "u-r1") as readonly unknown[], {
      trade_date: "2026-12-28",
      count: 2,
      points: [
        { time: "09:30:00", score: 71.2, up_count: 3500, down_count: 1400, zt_count: 80, dt_count: 2 },
        { time: "09:31:00", score: 72.5, up_count: 3600, down_count: 1300, zt_count: 85, dt_count: 1 },
      ],
    });

    for (const flag of ["privacyMode", "hideSymbols", "hideResearch"] as const) {
      deskState.privacyMode = false;
      deskState.hideSymbols = false;
      deskState.hideResearch = false;
      deskState[flag] = true;

      const hotHtml = renderWithQuery(
        qc,
        React.createElement(ThemeHotLiveStrip, { onSelectTheme: vi.fn(), onOpenStock: vi.fn() })
      );
      expect(hotHtml).toContain("theme-hot-live-privacy");
      expect(hotHtml).not.toContain("机密题材");
      expect(hotHtml).not.toContain("机密领涨股");
      expect(hotHtml).not.toContain("title=");

      const emoHtml = renderWithQuery(qc, React.createElement(EmotionMinuteCard, {}));
      expect(emoHtml).toContain("emotion-minute-privacy");
      expect(emoHtml).not.toContain("72.5");
      expect(emoHtml).not.toContain("data-series=");
    }
  });

  it("P1-12 & P1-13: QA exposes full list + 78-char expand; ExRights renders historical label & full history", () => {
    const qc = new QueryClient();
    const qa78 = "尊敬的投资者您好，公司四季度直营平台与社会渠道协同推进，核心单品批价与终端开瓶率保持稳健增长，目前产能利用率维持高位，相关详细财务数据请关注公司后续披露的定期报告。";
    expect(qa78.length).toBeGreaterThanOrEqual(78);
    expect(qa78.length).toBeLessThan(96);

    const qaItems = Array.from({ length: 15 }, (_, idx) => ({
      qa_id: `qa-${idx + 1}`,
      question: `问题 ${idx + 1}`,
      answer: qa78,
      published_at: `2026-12-${String(28 - idx).padStart(2, "0")} 16:00:00`,
    }));
    const exItems = Array.from({ length: 10 }, (_, idx) => ({
      ex_date: `2026-10-${String(15 - idx).padStart(2, "0")}`,
      cash_div_per_10: 1.2345,
      bonus_per_10: 0,
      transfer_per_10: 0,
      rights_per_10: 0,
      plan_summary: "每10股派1.2345元",
      days_from_ref: -idx,
      phase: idx === 0 ? "today" : "past",
    }));

    qc.setQueryData(stockEnrichmentQueryKey("600519.SH", "2026-10-15", "u-r1") as readonly unknown[], {
      symbol: "600519.SH",
      as_of: "2026-10-15",
      is_historical: true,
      holders_status: "empty",
      qa_status: "ok",
      ex_rights_status: "ok",
      top10_holders: { status: "empty", items: [] },
      interactive_qa: { status: "ok", items: qaItems },
      ex_rights: { status: "ok", items: exItems },
    });

    const qaHtml = renderWithQuery(
      qc,
      React.createElement(StockHoldersQaCard, { symbol: "600519.SH", asOfDay: "2026-10-15", initialTab: "qa" })
    );
    expect(qaHtml).toContain("展开全文");
    expect(qaHtml).toContain("展开全部 15 条问答");

    const exHtml = renderWithQuery(
      qc,
      React.createElement(StockExRightsStrip, { symbol: "600519.SH", asOfDay: "2026-10-15" })
    );
    expect(exHtml).toContain("当日除权");
    expect(exHtml).toContain("基准 2026-10-15");
    expect(exHtml).not.toContain("今日除权");

    const stripSrc = fs.readFileSync(
      path.resolve(__dirname, "../StockExRightsStrip.tsx"),
      "utf-8"
    );
    expect(stripSrc).toContain("items.slice(1).map");
    expect(stripSrc).not.toContain("items.slice(1, 6)");
  });
});
