import React, { isValidElement, type ReactElement } from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

(globalThis as { React?: typeof React }).React = React;
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiTodayPlanDeskPayload } from "@pgc-ai/api-contract";

const navMock = vi.hoisted(() => ({ pathname: "/trade", search: "", push: vi.fn(), replace: vi.fn() }));
const sheetStore = vi.hoisted(() => new Map<string, unknown>());
const apiMock = vi.hoisted(() => ({ kline: vi.fn(), stockKlineMarkers: vi.fn() }));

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

vi.mock("@/lib/api", () => ({ api: apiMock }));

import { middleware } from "@/middleware";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { marketDate } from "@/lib/marketDate";
import { todayPlanQuery } from "@/lib/todayPlan";
import { PreviewChart, previewDefaults } from "@/components/modals/PreviewChart";
import { historicalQuote } from "@/components/workstation/historicalQuote";
import { useChartQuote } from "@/components/workstation/useChartQuote";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";
import { AgentWarRoomWorkspace, resolveAgentTab } from "@/components/agent/AgentWarRoomWorkspace";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { Plan } from "@/components/trade/journal";
import type {
  KlineMarkersPayload,
  RollingDayPulse,
  UniversalKlineBar,
  UniversalKlineResponse,
} from "@/types/terminal";

const WEB_SRC = resolve(__dirname, "../..");
const BOOK_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const BOOK_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const VALID_JOB_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90";

type AnyEl = ReactElement<Record<string, unknown>>;

function findElement(node: unknown, predicate: (el: AnyEl) => boolean): AnyEl | null {
  if (!node) return null;
  if (Array.isArray(node)) {
    for (const item of node) {
      const hit = findElement(item, predicate);
      if (hit) return hit;
    }
    return null;
  }
  if (!isValidElement(node)) return null;
  const el = node as AnyEl;
  if (predicate(el)) return el;
  return findElement(el.props.children, predicate);
}

function makeBar(iso: string, c: number): UniversalKlineBar {
  return {
    iso, o: c, h: c, l: c, c, prev: c, pctChg: 0, turnoverYi: 1.5, vMult: 1,
    ma5: c, ma10: c, ma20: c, ma60: c, bollU: c, bollL: c, dif: 0, dea: 0, macd: 0,
  };
}

function makeQuote(symbol: string, bars: UniversalKlineBar[], adjApplied = false): UniversalKlineResponse {
  const last = bars.at(-1) ?? makeBar("2026-12-23", 10);
  return {
    symbol, code: symbol.slice(0, 6), name: "贵州茅台", industry: "白酒",
    period: "day", range: "1y", adj_applied: adjApplied, data_origin: "test",
    quote: {
      price: last.c, prevClose: last.prev, open: last.o, high: last.h, low: last.l,
      pctChg: last.pctChg, turnoverYi: last.turnoverYi, volMult: last.vMult,
      ma5: last.ma5, ma10: last.ma10, ma20: last.ma20, ma60: last.ma60,
      dif: last.dif, dea: last.dea, macd: last.macd,
    },
    bars,
    intraday_bars: [],
    chip_bins: [],
    curated: null,
  };
}

function makeFormalPlan(id: string, goal: string, low: number, savedAt: string): Plan {
  return {
    id, symbol: "688981.SH", name: "中芯国际", goal, low, high: low + 6, stop: low - 4, target: low + 14,
    status: "跟踪中", source: "正式预案", saved_at: savedAt, version: "1",
    book: {
      plan_id: id.replace(/^book:/, ""), name: "中芯国际", version: "1", revision: 1, generation: 1,
      action: "save", recorded_at: savedAt,
      terms: {
        symbol: "688981.SH", horizon: "short", goal, invalidation: "跌破防守价", primary: 0,
        scenarios: [{
          label: "低吸情景", low, high: low + 6, stop: low - 4, target: low + 14,
          conditions: ["缩量回踩均线"], response: "分批介入",
        }],
      },
      checks: {},
    },
  };
}

const emptySummary = { total: 1, formal_count: 1, watch_count: 0, ai_pending_count: 0, alert_count: 0, auction_ready_count: 0 };

describe("Batch A3 R2 regression suite (3 P0 + 9 P1)", () => {
  let client: QueryClient;

  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    navMock.pathname = "/trade";
    navMock.search = "";
    navMock.push.mockReset();
    navMock.replace.mockReset();
    sheetStore.clear();
    apiMock.kline.mockReset();
    apiMock.stockKlineMarkers.mockReset();
    useAuthStore.setState({
      authUser: { user_id: "u-r2", username: "tester_r2", nickname: "R2测试员", role: "user" } as never,
      accessToken: "tok-r2-valid",
    });
    useTerminalStore.setState({
      privacyMode: false, hideSymbols: false, hideResearch: false,
      drillModalOpen: false, klineAdjustMode: "qfq", showKlineMarkers: true,
    });
  });

  it("P0-1A: PreviewChart recomputes historical marker summary strictly from markers <= asOfDay", () => {
    const symbol = "600519.SH";
    const asOfDay = "2026-12-23";
    const quote = makeQuote(symbol, [makeBar("2026-12-22", 10), makeBar("2026-12-23", 10)]);
    const rawMarkers: KlineMarkersPayload = {
      symbol,
      name: "贵州茅台",
      board_limit_pct: 10,
      bar_count: 2,
      markers: [
        { date: "2026-12-22", kind: "zt", short_label: "涨停", title: "12-22 涨停", detail: "12-22 涨停", pct_chg: 10, close: 10, top_seat: "", auth_label: "", auth_grade: "", net_wan: 0, seats: [] },
        { date: "2026-12-25", kind: "zt", short_label: "涨停", title: "12-25 涨停", detail: "12-25 涨停", pct_chg: 10, close: 11, top_seat: "", auth_label: "", auth_grade: "", net_wan: 0, seats: [] },
      ],
      summary: {
        zt_count: 2,
        zb_count: 1,
        lhb_count: 1,
        high_conf_lhb_count: 1,
        latest_dna_tag: "2026-12-25 涨停",
      },
    };
    client.setQueryData(["preview-events", symbol, "6m", asOfDay], rawMarkers);
    client.setQueryData(["preview-events", symbol, "6m"], rawMarkers);

    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <PreviewChart
          symbol={symbol} period="day" range="6m" setPeriod={() => {}} setRange={() => {}}
          data={quote} busy={false} failed={false} reload={{ current: () => {} }}
          defaults={previewDefaults()} asOfDay={asOfDay}
        />
      </QueryClientProvider>
    );
    expect(html).toContain("1板");
    expect(html).not.toContain("2板");
    expect(html).not.toContain("2026-12-25");
  });

  it("P0-1B: useChartQuote forces unadjusted raw prices (adjust=none) under historical asOfDay", async () => {
    apiMock.kline.mockImplementation(
      async (_symbol: string, _period: string, _range: string, opts?: { adjust?: string }) => {
        const adj = opts?.adjust ?? "qfq";
        const close1223 = adj === "none" ? 10 : 5;
        return makeQuote(
          "600519.SH",
          [makeBar("2026-12-23", close1223), makeBar("2026-12-25", 5)],
          adj !== "none"
        );
      }
    );

    function Harness() {
      useChartQuote("600519.SH", "day", "1y", false, "2026-12-23");
      return null;
    }

    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Harness />
      </QueryClientProvider>
    );

    const queries = client.getQueryCache().getAll();
    expect(queries.length).toBeGreaterThan(0);
    const result = (await queries[0].fetch()) as UniversalKlineResponse;
    expect(apiMock.kline).toHaveBeenCalledWith(
      "600519.SH",
      "day",
      "1y",
      expect.objectContaining({ adjust: "none" })
    );
    expect(result.bars).toHaveLength(1);
    expect(result.bars[0].iso).toBe("2026-12-23");
    expect(result.bars[0].c).toBe(10);
  });

  it("P0-2: TodayPlanWorkspace focuses exact older formal plan B on same stock without falling back to newer plan A", () => {
    const planA = makeFormalPlan("book:plan-a", "新预案A-追突破", 100, "2026-12-25T09:10:00+08:00");
    const planB = makeFormalPlan("book:plan-b", "旧预案B-回踩低吸", 88, "2026-12-24T09:10:00+08:00");
    const desk: ApiTodayPlanDeskPayload = {
      trade_date: "2026-12-25", auction_phase: "CLOSED", auction_phase_label: "盘后", summary: emptySummary,
      items: [{
        symbol: "688981.SH", name: "中芯国际", industry: "半导体", tier: "formal", origin_label: "正式预案",
        sources: ["formal_plan"], added_at: "2026-12-25T09:10:00+08:00", cur_price: 96.8, cur_pct_chg: 2.35,
        trigger_position: "inside", trigger_label: "观察区内", dist_to_trigger_pct: 0, formal_plan_id: "book:plan-a",
        low: 100, high: 106, stop: 96, target: 114, note: "新预案A-追突破", book: planA.book as never,
      }],
    };

    client.setQueryData(todayPlanQuery("u-r2", "tok-r2-valid", null).queryKey, desk);
    client.setQueryData(["personal-plans", "u-r2", false, true], [planA, planB]);
    navMock.pathname = "/trade";
    navMock.search = "tab=plan&focusPlan=book:plan-b";

    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );

    expect(html).toContain('data-active-plan-id="book:plan-b"');
    expect(html).toContain("旧预案B-回踩低吸");
    expect(html).toContain("同股正式预案 (2)");
    expect(html).not.toContain('data-active-plan-id="book:plan-a"');
  });

  it("P0-3: TradeWorkspace ?book=<32-hex> and ?book=main immediately override persisted book B", () => {
    sheetStore.set("cn-book", BOOK_B);
    navMock.pathname = "/trade";
    navMock.search = `tab=positions&book=${BOOK_A}`;

    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TradeWorkspace />
      </QueryClientProvider>
    );
    const keysA = client
      .getQueryCache()
      .getAll()
      .map((q) => q.queryKey)
      .filter((k) => k[0] === "trade-journal");
    expect(keysA.some((k) => k[3] === BOOK_A)).toBe(true);
    expect(keysA.some((k) => k[3] === BOOK_B)).toBe(false);

    const client2 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    sheetStore.set("cn-book", BOOK_B);
    navMock.search = "tab=positions&book=main";
    renderToStaticMarkup(
      <QueryClientProvider client={client2}>
        <TradeWorkspace />
      </QueryClientProvider>
    );
    const keysMain = client2
      .getQueryCache()
      .getAll()
      .map((q) => q.queryKey)
      .filter((k) => k[0] === "trade-journal");
    expect(keysMain.some((k) => k[3] === "main")).toBe(true);
    expect(keysMain.some((k) => k[3] === BOOK_B)).toBe(false);
  });

  it("P1-1: compound legacy URLs resolve in strictly 1 HTTP 307 hop with zero second redirect", () => {
    const cases: [string, string][] = [
      ["http://127.0.0.1:3000/plan?view=trade&tab=plans", "/trade?tab=plan"],
      ["http://127.0.0.1:3000/plan?view=review&tab=clips&day=2026-12-25", "/review?day=2026-12-25"],
    ];
    for (const [input, expectedPath] of cases) {
      const first = middleware(new NextRequest(input));
      expect(first.status).toBe(307);
      const loc = first.headers.get("location") ?? "";
      const parsed = new URL(loc, "http://127.0.0.1:3000");
      expect(parsed.pathname + parsed.search).toBe(expectedPath);

      const second = middleware(new NextRequest(parsed.toString()));
      expect(second.status).not.toBe(307);
    }
  });

  it("P1-2: blocks backslash open redirects in sanitizeNextUrl and ignores forged Host/X-Forwarded-Host", () => {
    expect(sanitizeNextUrl("/\\evil.com")).toBe("/");
    expect(sanitizeNextUrl("/\\/evil.com")).toBe("/");
    expect(sanitizeNextUrl("\\evil.com")).toBe("/");
    expect(sanitizeNextUrl("//evil.com")).toBe("/");
    expect(sanitizeNextUrl("https://evil.com/p")).toBe("/");
    expect(sanitizeNextUrl("javascript:alert(1)")).toBe("/");
    expect(sanitizeNextUrl("/trade\r\nSet-Cookie: a=1")).toBe("/");

    const res = middleware(
      new NextRequest("http://127.0.0.1:3000/plan?symbol=600519.SH", {
        headers: {
          "x-forwarded-host": "evil.com",
          host: "evil.com",
        },
      })
    );
    expect(res.status).toBe(307);
    const location = res.headers.get("location") ?? "";
    expect(location.toLowerCase()).not.toContain("evil.com");
    expect(location).toContain("/trade?tab=plan&symbol=600519.SH");
  });

  it("P1-3: historicalQuote recomputes weekly and monthly MACD after aggregating OHLCV bars", () => {
    const daily = makeQuote("600519.SH", [
      makeBar("2026-11-27", 10),
      makeBar("2026-12-01", 10),
      makeBar("2026-12-21", 10),
      makeBar("2026-12-23", 11),
    ]);

    const week = historicalQuote(daily, "week", "2026-12-23")!;
    const month = historicalQuote(daily, "month", "2026-12-23")!;
    expect(week.bars.at(-1)?.macd).toBeCloseTo(0.128, 3);
    expect(month.bars.at(-1)?.macd).toBeCloseTo(0.128, 3);
    expect((week.bars.at(-1)?.dif ?? 0) > 0).toBe(true);
    expect((month.bars.at(-1)?.dif ?? 0) > 0).toBe(true);
  });

  it("P1-4: TodayPlanWorkspace clears focusPlan URL parameter when switching to another stock", () => {
    const desk: ApiTodayPlanDeskPayload = {
      trade_date: "2026-12-25", auction_phase: "CLOSED", auction_phase_label: "盘后",
      summary: { ...emptySummary, total: 2, formal_count: 0, watch_count: 2 },
      items: [
        { symbol: "600410.SH", name: "华胜天成", tier: "watch", origin_label: "自选", sources: ["manual"], added_at: "2026-12-25T09:10:00+08:00", trigger_position: "waiting", trigger_label: "观察中", dist_to_trigger_pct: null, formal_plan_id: "book:plan-410" },
        { symbol: "600519.SH", name: "贵州茅台", tier: "watch", origin_label: "自选", sources: ["manual"], added_at: "2026-12-25T09:12:00+08:00", trigger_position: "waiting", trigger_label: "观察中", dist_to_trigger_pct: null },
      ],
    };
    client.setQueryData(todayPlanQuery("u-r2", "tok-r2-valid", null).queryKey, desk);
    client.setQueryData(["personal-plans", "u-r2", false, true], []);
    navMock.pathname = "/trade";
    navMock.search = "tab=plan&focusPlan=book:plan-410";
    vi.stubGlobal("window", {
      location: {
        href: "http://localhost/trade?tab=plan&focusPlan=book:plan-410",
        pathname: "/trade",
        search: "?tab=plan&focusPlan=book:plan-410",
        hash: "",
      },
      history: { replaceState: vi.fn() },
    });

    let captured: ReactElement | null = null;
    function Capture() {
      const el = TodayPlanWorkspace({ embedded: true }) as ReactElement;
      if (typeof el.type === "function") {
        captured = (el.type as (p: Record<string, unknown>) => ReactElement)(el.props as Record<string, unknown>);
      }
      return el;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Capture />
      </QueryClientProvider>
    );

    const listPane = findElement(captured, (el) => typeof el.props.select === "function");
    expect(listPane).not.toBeNull();
    (listPane!.props.select as (sym: string) => void)("600519.SH");
    expect(navMock.replace).toHaveBeenCalled();
    const targetUrl = String(navMock.replace.mock.calls.at(-1)?.[0] ?? "");
    expect(targetUrl).toContain("symbol=600519.SH");
    expect(targetUrl).not.toContain("focusPlan=");
  });

  it("P1-5: marketDate syncs top bar historical date for /theme?tab=echelon and /theme?tab=atlas", () => {
    const days = [
      { iso: "2026-12-23" },
      { iso: "2026-12-25" },
    ] as Pick<RollingDayPulse, "iso">[];
    expect(marketDate({ view: "theme", search: "tab=echelon", days, calendar: 0, overview: null }).day).toBe(
      "2026-12-23"
    );
    expect(marketDate({ view: "theme", search: "tab=atlas", days, calendar: 0, overview: null }).day).toBe(
      "2026-12-23"
    );
  });

  it("P1-6: AgentWarRoomWorkspace clears job_id and revision when returning from historical report to picks", () => {
    const replaced: string[] = [];
    vi.stubGlobal("window", {
      location: {
        href: `http://localhost/agent?tab=briefs&job_id=${VALID_JOB_ID}&revision=2`,
        pathname: "/agent",
        search: `?tab=briefs&job_id=${VALID_JOB_ID}&revision=2`,
        hash: "",
      },
      history: {
        replaceState: (_s: unknown, _t: string, next: string) => replaced.push(next),
      },
    });
    navMock.pathname = "/agent";
    navMock.search = `tab=briefs&job_id=${VALID_JOB_ID}&revision=2`;

    let tree: ReactElement | null = null;
    function Grab() {
      const el = AgentWarRoomWorkspace() as ReactElement;
      if (typeof el.type === "function") {
        tree = (el.type as (p: Record<string, unknown>) => ReactElement)(el.props as Record<string, unknown>);
      }
      return el;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Grab />
      </QueryClientProvider>
    );

    const tabs = findElement(tree, (el) => typeof el.props.onChange === "function" && el.props.ariaLabel === "AI 情报室主视图");
    expect(tabs).not.toBeNull();
    (tabs!.props.onChange as (next: string) => void)("picks");
    expect(replaced.at(-1)).toBe("/agent");
    expect(resolveAgentTab(new URLSearchParams(""))).toBe("picks");
  });

  it("P1-7: hideResearch keeps K-line drill accessible while hideSymbols blocks it across store, tools, nav and shell", () => {
    useTerminalStore.setState({ hideResearch: true, hideSymbols: false, drillModalOpen: false });
    useTerminalStore.getState().openDrillModal();
    expect(useTerminalStore.getState().drillModalOpen).toBe(true);

    useTerminalStore.setState({ hideResearch: false, hideSymbols: true, drillModalOpen: false });
    useTerminalStore.getState().openDrillModal();
    expect(useTerminalStore.getState().drillModalOpen).toBe(false);

    const shellSrc = readFileSync(resolve(WEB_SRC, "components/layout/TerminalShell.tsx"), "utf8");
    const toolsSrc = readFileSync(resolve(WEB_SRC, "components/layout/FlightDeckTools.tsx"), "utf8");
    const navSrc = readFileSync(resolve(WEB_SRC, "components/layout/PrimaryNavRail.tsx"), "utf8");
    expect(shellSrc).toContain("{!hideSymbols && drillModalOpen && <KlineDrillModal />}");
    expect(toolsSrc).toContain("{!hideSymbols && (");
    expect(navSrc).toContain('item.label !== "K 线练盘"');
  });
});
