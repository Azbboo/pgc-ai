import React, { isValidElement, type ReactElement } from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiTodayPlanDeskPayload } from "@pgc-ai/api-contract";

(globalThis as { React?: typeof React }).React = React;

const navMock = vi.hoisted(() => ({ pathname: "/trade", search: "", push: vi.fn(), replace: vi.fn() }));
const sheetStore = vi.hoisted(() => new Map<string, unknown>());
const reqMock = vi.hoisted(() => vi.fn());

type MockAuthUser = { user_id: string; username: string; nickname: string; role: string } | null;
type MockAuthState = {
  authUser: MockAuthUser; generation: number; accessToken: string | null;
  setAuth: (user: MockAuthUser, token: string | null) => void; clearAuth: () => void;
};
const authMock = vi.hoisted((): MockAuthState => {
  const state: MockAuthState = {
    authUser: null, generation: 0, accessToken: null,
    setAuth(user, token) { state.authUser = user; state.accessToken = token; state.generation += 1; },
    clearAuth() { state.authUser = null; state.accessToken = null; state.generation += 1; },
  };
  return state;
});

vi.mock("@/stores/useAuthStore", () => {
  const useAuthStore = Object.assign(
    (sel?: (s: typeof authMock) => unknown) => (sel ? sel(authMock) : authMock),
    {
      getState: () => authMock, getInitialState: () => authMock,
      setState: (patch: Partial<typeof authMock>) => Object.assign(authMock, patch),
      subscribe: () => () => {},
    }
  );
  return { useAuthStore, hasSessionHint: () => false, setSessionHint: () => {}, PGC_SESSION_HINT_KEY: "pgc_session_hint" };
});

vi.mock("next/navigation", () => ({
  usePathname: () => navMock.pathname,
  useSearchParams: () => new URLSearchParams(navMock.search),
  useRouter: () => ({ push: navMock.push, replace: navMock.replace }),
}));

vi.mock("@/hooks/useSheetField", () => ({
  useSheetField: <T,>(key: string, initial: T): [T, (next: T | ((prev: T) => T)) => void] => {
    const current = sheetStore.has(key) ? (sheetStore.get(key) as T) : initial;
    return [current, (next) => sheetStore.set(key, typeof next === "function" ? (next as (prev: T) => T)(current) : next)];
  },
}));

vi.mock("@/lib/httpClient", async () => {
  const actual = await vi.importActual<typeof import("@/lib/httpClient")>("@/lib/httpClient");
  return { ...actual, request: reqMock };
});

import { todayPlanQuery } from "@/lib/todayPlan";
import { PreviewChart, previewDefaults } from "@/components/modals/PreviewChart";
import { historicalMarkers } from "@/components/workstation/historicalQuote";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KlineMarkersPayload, UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

const WEB_SRC = resolve(__dirname, "../..");
const PLAN_A_ID = "1111111111111111111111111111111a";
const PLAN_B_ID = "2222222222222222222222222222222b";

type AnyEl = ReactElement<Record<string, unknown>>;

function findElement(node: unknown, pred: (el: AnyEl) => boolean): AnyEl | null {
  if (!node) return null;
  if (Array.isArray(node)) {
    for (const item of node) {
      const hit = findElement(item, pred);
      if (hit) return hit;
    }
    return null;
  }
  if (!isValidElement(node)) return null;
  const el = node as AnyEl;
  if (pred(el)) return el;
  return findElement(el.props.children, pred);
}

function makeBar(iso: string, c: number, prev: number, pctChg: number): UniversalKlineBar {
  return {
    iso, o: c, h: c, l: c, c, prev, pctChg, turnoverYi: 12.6, vMult: 1.2,
    ma5: c, ma10: c, ma20: c, ma60: c, bollU: c, bollL: c, dif: 0, dea: 0, macd: 0,
  };
}

describe("Batch A3 R4 micro-closure regression suite (3 P0 + 3 P1)", () => {
  let client: QueryClient;

  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    navMock.pathname = "/trade";
    navMock.search = "";
    navMock.push.mockReset();
    navMock.replace.mockReset();
    sheetStore.clear();
    reqMock.mockReset();
    useAuthStore.setState({
      authUser: { user_id: "u-r4", username: "tester_r4", nickname: "R4测试员", role: "user" } as never,
      accessToken: "tok-r4-valid",
    });
    useTerminalStore.setState({
      privacyMode: false, hideSymbols: false, hideResearch: false,
      drillModalOpen: false, klineAdjustMode: "qfq", showKlineMarkers: true,
    });
  });

  it("P0-1: empty refreshed bars never leak stale cached qfq 5.00 in PreviewChart or historicalMarkers", () => {
    const symbol = "600519.SH";
    const asOfDay = "2026-12-23";
    const cachedMarkers: KlineMarkersPayload = {
      symbol, name: "贵州茅台", board_limit_pct: 10, bar_count: 2,
      markers: [{
        date: "2026-12-22", kind: "zt", short_label: "板", title: "涨停基因（板）",
        detail: "2026-12-22 封死涨停 5.00 (+10.00%) · 成交 12.6亿",
        pct_chg: 10, close: 5.0, top_seat: "", auth_label: "", auth_grade: "", net_wan: 0, seats: [],
      }],
      summary: { zt_count: 1, zb_count: 0, lhb_count: 0, high_conf_lhb_count: 0, latest_dna_tag: "板" },
    };
    const emptyQuote: UniversalKlineResponse = {
      symbol, code: "600519", name: "贵州茅台", industry: "白酒",
      period: "day", range: "6m", adj_applied: false, data_origin: "test",
      quote: { price: 0, prevClose: 0, open: 0, high: 0, low: 0, pctChg: 0, turnoverYi: 0, volMult: null, ma5: 0, ma10: 0, ma20: 0, ma60: 0, dif: 0, dea: 0, macd: 0 },
      bars: [], intraday_bars: [], chip_bins: [], curated: null,
    };
    client.setQueryData(["preview-events", symbol, "6m", asOfDay], cachedMarkers);

    // 1) PreviewChart hides stale cached markers when refreshed unadjusted bars are empty
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <PreviewChart
          symbol={symbol} period="day" range="6m" setPeriod={() => {}} setRange={() => {}}
          data={emptyQuote} busy={false} failed={false} reload={{ current: () => {} }}
          defaults={previewDefaults()} asOfDay={asOfDay}
        />
      </QueryClientProvider>
    );
    expect(html).not.toContain("5.00");

    // 2) historicalMarkers with undefined or [] unadjustedBars MUST sanitize price to null / —
    for (const barsArg of [undefined, [] as UniversalKlineBar[]]) {
      const sanitized = historicalMarkers(cachedMarkers, asOfDay, barsArg);
      expect(sanitized.markers[0].close).toBeNull();
      expect(sanitized.markers[0].pct_chg).toBeNull();
      expect(sanitized.markers[0].detail).toContain("封死涨停 —");
      expect(sanitized.markers[0].detail).not.toContain("5.00");
    }
  });

  it("P0-2: unresolved focusPlan=B disables left-row remove/archive UI and blocks DELETE callback on Plan A", async () => {
    const desk: ApiTodayPlanDeskPayload = {
      trade_date: "2026-12-25", auction_phase: "CLOSED", auction_phase_label: "盘后",
      summary: { total: 1, formal_count: 1, watch_count: 0, ai_pending_count: 0, alert_count: 0, auction_ready_count: 0 },
      items: [{
        symbol: "688981.SH", name: "中芯国际", industry: "半导体", tier: "formal", origin_label: "正式预案",
        sources: ["formal_plan"], added_at: "2026-12-25T09:10:00+08:00", cur_price: 96.8, cur_pct_chg: 2.35,
        trigger_position: "inside", trigger_label: "观察区内", dist_to_trigger_pct: 0,
        formal_plan_id: "book:" + PLAN_A_ID,
        formal_revisions: [{ plan_id: PLAN_A_ID, revision: 1 }],
      }],
    };
    client.setQueryData(todayPlanQuery("u-r4", "tok-r4-valid", null).queryKey, desk);
    navMock.pathname = "/trade";
    navMock.search = `tab=plan&focusPlan=book:${PLAN_B_ID}`;

    let captured: ReactElement | null = null;
    function Capture() {
      const el = TodayPlanWorkspace({ embedded: true }) as ReactElement;
      if (typeof el.type === "function") {
        captured = (el.type as (p: Record<string, unknown>) => ReactElement)(el.props as Record<string, unknown>);
      }
      return el;
    }
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Capture />
      </QueryClientProvider>
    );
    // Left-row remove trigger is disabled while focusPlan=B is pending/unresolved
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*aria-label="移出中芯国际"|<button[^>]*aria-label="移出中芯国际"[^>]*disabled=""/);

    // Direct invocation of list pane save({ kind: "remove", archive: [...] }) must return false with 0 DELETE calls
    const listPane = findElement(captured, (el) => typeof el.props.save === "function" && Array.isArray(el.props.rows));
    expect(listPane).not.toBeNull();
    const ok = await (listPane!.props.save as (c: unknown) => Promise<boolean>)({
      kind: "remove", symbol: "688981.SH", archive: [{ plan_id: PLAN_A_ID, revision: 1 }],
    });
    expect(ok).toBe(false);
    expect(reqMock).not.toHaveBeenCalled();
  });

  it("P0-3: switching ?book=paper to actual updates URL via router.replace and fullSearch clears pending account override", () => {
    navMock.pathname = "/trade";
    navMock.search = "book=paper&focusStock=688981.SH";

    let capturedHome: ReactElement | null = null;
    function Capture() {
      const scopeEl = TradeWorkspace() as ReactElement;
      if (typeof scopeEl.type === "function") {
        const homeEl = (scopeEl.type as (p: Record<string, unknown>) => ReactElement)(scopeEl.props as Record<string, unknown>);
        if (typeof homeEl.type === "function") {
          capturedHome = (homeEl.type as (p: Record<string, unknown>) => ReactElement)(homeEl.props as Record<string, unknown>);
        }
      }
      return scopeEl;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Capture />
      </QueryClientProvider>
    );
    const navBar = findElement(capturedHome, (el) => typeof el.props.selectAccount === "function");
    expect(navBar).not.toBeNull();
    (navBar!.props.selectAccount as (a: "actual" | "paper") => void)("actual");
    expect(navMock.replace).toHaveBeenCalled();
    const nextUrl = String(navMock.replace.mock.calls.at(-1)?.[0] ?? "");
    expect(nextUrl).not.toContain("book=paper");
    expect(nextUrl).toContain("focusStock=688981.SH");

    const tradeSrc = readFileSync(resolve(WEB_SRC, "components/trade/TradeWorkspace.tsx"), "utf8");
    expect(tradeSrc).toContain("pendingAccountRef.current.fromSearch !== fullSearch");
  });

  it("P1-1: 10-seat LHB truncated to 8 seats still counts high_conf_lhb_count=1 via authoritative 真席买 label", () => {
    const eightLowSeats = Array.from({ length: 8 }, (_, i) => ({
      side: "SELL" as const, seat_name: `普通营业部${i + 1}`, trader_name: `席位${i + 1}`,
      role_type: "NORMAL", buy_wan: 0, sell_wan: 1000 - i * 50, net_wan: -(1000 - i * 50),
      auth_grade: "LOW", auth_label: "普通", auth_reason: "非买席",
    }));
    const raw: KlineMarkersPayload = {
      symbol: "600519.SH", name: "贵州茅台", board_limit_pct: 10, bar_count: 1,
      markers: [{
        date: "2026-12-22", kind: "lhb_buy", short_label: "板·真席买",
        title: "机构专用 领衔净买 +800万",
        detail: "2026-12-22 收10.00 (+10.00%) · 涨停上榜 · 头号席位 机构专用(高可信)",
        pct_chg: 10, close: 10, top_seat: "机构专用", auth_label: "高可信", auth_grade: "HIGH", net_wan: 800,
        seats: eightLowSeats,
      }],
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "板·真席买" },
    };
    const res = historicalMarkers(raw, "2026-12-23", [makeBar("2026-12-22", 10, 9.09, 10)]);
    expect(res.summary.zt_count).toBe(1);
    expect(res.summary.lhb_count).toBe(1);
    expect(res.summary.high_conf_lhb_count).toBe(1);
  });

  it("P1-5: prefix-anchored price rewrite preserves +7.98% when qfq close equals 7.98 and syncs header/body pct_chg", () => {
    // Codex exact counterexample: 14.78 -> 15.96 (+7.98%), future 2x split makes qfq close = 7.98
    const raw: KlineMarkersPayload = {
      symbol: "600519.SH", name: "贵州茅台", board_limit_pct: 10, bar_count: 1,
      markers: [{
        date: "2026-12-22", kind: "lhb_buy", short_label: "板·真席买",
        title: "游资甲 领衔净买 +1200万",
        detail: "2026-12-22 收7.98 (+7.98%) · 涨停上榜 · 头号席位 游资甲(高可信)",
        pct_chg: 7.98, close: 7.98, top_seat: "游资甲", auth_label: "高可信", auth_grade: "HIGH", net_wan: 1200,
        seats: [],
      }],
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "板·真席买" },
    };
    const res = historicalMarkers(raw, "2026-12-23", [makeBar("2026-12-22", 15.96, 14.78, 7.98)]);
    expect(res.markers[0].close).toBe(15.96);
    expect(res.markers[0].pct_chg).toBe(7.98);
    expect(res.markers[0].detail).toContain("收15.96 (+7.98%)");
    expect(res.markers[0].detail).not.toContain("+15.96%");

    // Also verify pctChg fallback from prev -> c keeps header & body 100% consistent when bar.pctChg is 0
    const resSync = historicalMarkers(raw, "2026-12-23", [makeBar("2026-12-22", 10.0, 9.09, 0)]);
    expect(resSync.markers[0].pct_chg).toBe(10.01);
    expect(resSync.markers[0].detail).toContain("收10.00 (+10.01%)");
  });
});
