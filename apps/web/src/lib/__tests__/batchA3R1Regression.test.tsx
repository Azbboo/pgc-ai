import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import React, { isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NextRequest } from "next/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { middleware } from "@/middleware";
import { buildLegacyRedirectUrl, legacyAgentRedirectUrl, legacyReviewRedirectUrl } from "@/lib/legacyRoute";
import { researchNotesApi } from "@/lib/researchNotesApi";
import { historicalQuote } from "@/components/workstation/historicalQuote";
import { resolveAgentTab } from "@/components/agent/AgentWarRoomWorkspace";
import { EchelonWorkspace } from "@/components/echelon/EchelonWorkspace";
import { buildCnPaletteCommands } from "@/components/modals/commandPaletteCommands";
import { StockQuickViewModal } from "@/components/modals/StockQuickViewModal";
import { TodayPlanToolbar } from "@/components/plan/TodayPlanToolbar";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";
import { QuickStockNotes } from "@/components/shared/QuickStockNotes";
import { MarketPanoramaWorkspace } from "@/components/theme/MarketPanoramaWorkspace";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";
import { ReadingPosition } from "@/stores/readingPosition";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const navMock = vi.hoisted(() => ({
  search: "",
  pathname: "/",
  push: vi.fn(),
  replace: vi.fn(),
  useStateOverride: null as ((init: unknown) => [unknown, (v: unknown) => void] | null) | null,
}));

const chartQuoteSpy = vi.hoisted(() =>
  vi.fn(() => ({
    data: null,
    busy: false,
    failed: false,
    reload: { current: () => {} },
  }))
);

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react") & { default: typeof import("react") }>("react");
  const patchedUseState = ((init: unknown) => {
    const hit = navMock.useStateOverride?.(init);
    return hit ?? actual.useState(init as never);
  }) as typeof actual.useState;
  return { ...actual, default: actual.default, useState: patchedUseState };
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: navMock.push, replace: navMock.replace, prefetch: vi.fn() }),
  usePathname: () => navMock.pathname,
  useSearchParams: () => new URLSearchParams(navMock.search),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@/components/workstation/useChartQuote", () => ({
  useChartQuote: chartQuoteSpy,
  useReferencePrice: () => undefined,
}));

const WEB_SRC = resolve(__dirname, "../..");

function findElement(node: ReactNode, pred: (el: ReactElement<Record<string, unknown>>) => boolean): ReactElement<Record<string, unknown>> | null {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) {
    for (const child of node) {
      const hit = findElement(child, pred);
      if (hit) return hit;
    }
    return null;
  }
  if (!isValidElement<Record<string, unknown>>(node)) return null;
  if (pred(node)) return node;
  if (typeof node.type === "function") {
    try {
      const rendered = (node.type as (p: Record<string, unknown>) => ReactNode)(node.props);
      const hit = findElement(rendered, pred);
      if (hit) return hit;
    } catch {
      // ignore components that require hooks not invoked outside render
    }
  }
  return findElement(node.props.children as ReactNode, pred);
}

describe("Batch A3 R1 regression (P0-1..P0-4 & P1-1..P1-9)", () => {
  let client: QueryClient;

  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    navMock.search = "";
    navMock.pathname = "/";
    navMock.push.mockClear();
    navMock.replace.mockClear();
    navMock.useStateOverride = null;
    chartQuoteSpy.mockClear();
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useTerminalStore.setState({ ...useTerminalStore.getInitialState(), places: new ReadingPosition() });
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    navMock.useStateOverride = null;
    client.clear();
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("P0-1: HistoricalStock passes asOfDay to useChartQuote and truncates monthly bars at cutoff", () => {
    useTerminalStore.setState({
      quickViewSymbol: "600519.SH",
      quickViewDay: "2026-12-23",
      quickViewQueue: [{ symbol: "600519.SH", name: "贵州茅台" }],
      quickViewIndex: 0,
    });
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <StockQuickViewModal />
      </QueryClientProvider>
    );
    expect(chartQuoteSpy).toHaveBeenCalled();
    const args = chartQuoteSpy.mock.calls[0] as unknown[];
    expect(args[0]).toBe("600519.SH");
    expect(args[4]).toBe("2026-12-23");

    const raw = {
      symbol: "600519.SH",
      code: "600519",
      name: "贵州茅台",
      industry: "白酒",
      period: "day",
      data_origin: "local",
      quote: { price: 1600, prevClose: 1580, open: 1580, high: 1610, low: 1575, pctChg: 1.27 },
      bars: [
        { iso: "2026-12-22", o: 1500, h: 1520, l: 1490, c: 1510, prev: 1500, pctChg: 0.67, vol: 100, turnoverYi: 10, turnoverKnown: true, hasTrades: true, ma5: 0, ma10: 0, ma20: 0, ma60: 0, dif: 0, dea: 0, macd: 0 },
        { iso: "2026-12-23", o: 1510, h: 1530, l: 1505, c: 1525, prev: 1510, pctChg: 0.99, vol: 100, turnoverYi: 11, turnoverKnown: true, hasTrades: true, ma5: 0, ma10: 0, ma20: 0, ma60: 0, dif: 0, dea: 0, macd: 0 },
        { iso: "2026-12-25", o: 1580, h: 1610, l: 1575, c: 1600, prev: 1525, pctChg: 4.92, vol: 200, turnoverYi: 20, turnoverKnown: true, hasTrades: true, ma5: 0, ma10: 0, ma20: 0, ma60: 0, dif: 0, dea: 0, macd: 0 },
      ],
    } as unknown as Parameters<typeof historicalQuote>[0];
    const monthly = historicalQuote(raw, "month", "2026-12-23");
    expect(monthly?.bars.every((b) => b.iso <= "2026-12-23")).toBe(true);
    expect(monthly?.quote.price).toBe(1525);
    expect(monthly?.latest_trade_date).toBe("2026-12-23");
  });

  it("P0-2: TodayPlanWorkspace honors focusPlan and past=1 archive, and toolbar links to past=1", () => {
    useAuthStore.getState().setAuth({ user_id: "u1", username: "trader", role: "member" } as never, "tok-1");
    const deskPayload = {
      trade_date: "2026-12-25",
      auction_phase: "closed",
      auction_phase_label: "已收盘",
      summary: { total: 2, formal_count: 2, watch_count: 0, ai_pending_count: 0, auction_ready_count: 0, alert_count: 0 },
      items: [
        { symbol: "600519.SH", name: "贵州茅台", tier: "formal", origin_label: "正式预案", sources: [], added_at: "2026-12-25T09:00:00", trigger_position: "watching", trigger_label: "观察中", dist_to_trigger_pct: 1, formal_plan_id: "plan-1" },
        { symbol: "688981.SH", name: "中芯国际", tier: "formal", origin_label: "正式预案", sources: [], added_at: "2026-12-25T09:05:00", trigger_position: "triggered", trigger_label: "已触发", dist_to_trigger_pct: 2, formal_plan_id: "plan-2" },
      ],
    };
    client.setQueryData(["today-plan-desk", "u1", null], deskPayload);

    navMock.pathname = "/trade";
    navMock.search = "tab=plan&focusPlan=plan-2";
    const focusedHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );
    expect(focusedHtml).toContain("已定位到 中芯国际");

    const toolbarHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanToolbar data={deskPayload as never} save={vi.fn()} busy={false} refresh={vi.fn()} refreshing={false} />
      </QueryClientProvider>
    );
    expect(toolbarHtml).toContain("/trade?tab=plan&amp;past=1");

    client.setQueryData(["personal-plans", "u1", true, false], [
      {
        id: "book:arch-1",
        symbol: "300750.SZ",
        name: "宁德时代",
        source: "手动",
        status: "已归档",
        goal: "回踩均线观察",
        low: 250,
        high: 260,
        stop: 240,
        target: 290,
        version: "v1",
        saved_at: "2026-12-20",
        book: {
          plan_id: "arch-1",
          revision: 1,
          generation: 1,
          version: "v1",
          terms: { invalidation: "跌破240", primary: 0, scenarios: [{ label: "情景1", conditions: ["缩量"], response: "低吸" }] },
          checks: {},
        },
      },
    ]);
    navMock.search = "tab=plan&past=1";
    const pastHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );
    expect(pastHtml).toContain("历史归档预案");
    expect(pastHtml).toContain("宁德时代");
    expect(pastHtml).toContain("历史与恢复");
  });

  it("P0-3: legacyRoute preserves target-consumed query params across agent and review redirects", () => {
    expect(legacyAgentRedirectUrl({ mode: "brief", symbol: "600519.SH" })).toBe("/agent?tab=briefs&symbol=600519.SH");
    expect(legacyReviewRedirectUrl({ tab: "clips", day: "2026-12-25" })).toBe("/review?day=2026-12-25");
    expect(legacyReviewRedirectUrl({ tab: "ledger", day: "2026-12-25", book: "A" })).toBe("/trade?day=2026-12-25&book=A");
  });

  it("P0-4: guest TradeWorkspace login link preserves full current path and query parameters", () => {
    navMock.pathname = "/trade";
    navMock.search = "tab=plan&symbol=600519.SH&day=2026-12-25";
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TradeWorkspace />
      </QueryClientProvider>
    );
    expect(html).toContain(
      "/login?next=%2Ftrade%3Ftab%3Dplan%26symbol%3D600519.SH%26day%3D2026-12-25"
    );
  });

  it("P1-1: /plan?view=review&symbol=600519.SH redirects in a single 307 hop directly to /review", () => {
    expect(buildLegacyRedirectUrl("plan", { view: "review", symbol: "600519.SH" })).toBe(
      "/review?tab=plan&symbol=600519.SH"
    );
    const res = middleware(
      new NextRequest("http://localhost:13000/plan?view=review&symbol=600519.SH", {
        headers: { host: "127.0.0.1:13000" },
      })
    );
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://127.0.0.1:13000/review?tab=plan&symbol=600519.SH");
  });

  it("P1-2 & P1-3: middleware emits strict same-origin 307 for /trade?tab=plans and /plan preserving 127.0.0.1 host", () => {
    const rPlans = middleware(
      new NextRequest("http://localhost:13000/trade?tab=plans&focusPlan=p2&past=1", {
        headers: { host: "127.0.0.1:13000" },
      })
    );
    expect(rPlans.status).toBe(307);
    expect(rPlans.headers.get("location")).toBe("http://127.0.0.1:13000/trade?tab=plan&focusPlan=p2&past=1");

    const rPlan = middleware(
      new NextRequest("http://localhost:13000/plan?symbol=600519.SH", {
        headers: { host: "127.0.0.1:13000" },
      })
    );
    expect(rPlan.status).toBe(307);
    expect(rPlan.headers.get("location")).toBe("http://127.0.0.1:13000/trade?tab=plan&symbol=600519.SH");
    expect(rPlan.headers.get("location")).not.toContain("localhost");
  });

  it("P1-4: TradeWorkspace does not key JournalScope on the entire URL query string", () => {
    useAuthStore.getState().setAuth({ user_id: "u1", username: "trader", role: "member" } as never, "tok-1");
    const keys: Array<string | null> = [];
    function Grab() {
      const el = TradeWorkspace() as ReactElement | null;
      keys.push(el?.key ?? null);
      return null;
    }
    navMock.pathname = "/trade";
    navMock.search = "tab=history&book=A";
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Grab />
      </QueryClientProvider>
    );
    navMock.search = "tab=review";
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Grab />
      </QueryClientProvider>
    );
    expect(keys).toEqual(["u1", "u1"]);
  });

  it("P1-5: QuickStockNotes writes saved notes into the same query cache key read by useNotebook", async () => {
    useAuthStore.getState().setAuth({ user_id: "u1", username: "trader", role: "member" } as never, "tok-1");
    const savedNotebook = {
      notes: [
        {
          id: "n-1",
          symbol: "600519.SH",
          horizon: "general",
          title: "突破观察",
          thesis: "突破观察",
          counter: "跌破1500",
          evidence: "",
          deadline: null,
          created_at: "2026-12-25T10:00:00+08:00",
          updated_at: "2026-12-25T10:00:00+08:00",
        },
      ],
      shared: [],
    };
    const createSpy = vi.spyOn(researchNotesApi, "create").mockResolvedValue(savedNotebook as never);

    let tree: ReactElement | null = null;
    function Capture() {
      tree = QuickStockNotes({ symbol: "600519.SH", name: "贵州茅台", defaultOpen: true }) as ReactElement;
      return tree;
    }
    let emptyStringCalls = 0;
    navMock.useStateOverride = (init) => {
      if (init === "") {
        emptyStringCalls += 1;
        if (emptyStringCalls === 1) return ["突破观察", vi.fn()];
        if (emptyStringCalls === 2) return ["跌破1500", vi.fn()];
      }
      return null;
    };
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Capture />
      </QueryClientProvider>
    );
    navMock.useStateOverride = null;
    const form = findElement(tree, (el) => el.type === "form");
    expect(form).not.toBeNull();
    (form!.props.onSubmit as (e: { preventDefault: () => void }) => void)({ preventDefault: () => {} });
    await new Promise((r) => setTimeout(r, 0));
    expect(createSpy).toHaveBeenCalledTimes(1);
    const cached = client.getQueryData<{ notes: Array<{ id: string }> }>(["user", "u1", "notebook"]);
    expect(cached?.notes).toHaveLength(1);
    expect(cached?.notes[0]?.id).toBe("n-1");
    // Re-rendering QuickStockNotes now displays the newly saved note immediately from useNotebook's cache
    const afterHtml = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <QuickStockNotes symbol="600519.SH" name="贵州茅台" defaultOpen />
      </QueryClientProvider>
    );
    expect(afterHtml).toContain("突破观察");
  });

  it("P1-6: /theme cross-tab switches clear conflicting sector and track query parameters", () => {
    const replaced: string[] = [];
    vi.stubGlobal("window", {
      location: {
        href: "http://localhost/theme?sector=SUB:CYBERSEC",
        pathname: "/theme",
        search: "?sector=SUB:CYBERSEC",
        hash: "",
      },
      history: {
        replaceState: (_s: unknown, _t: string, next: string) => replaced.push(next),
      },
    });
    navMock.pathname = "/theme";
    navMock.search = "sector=SUB:CYBERSEC";
    let tree1: ReactElement | null = null;
    function Grab1() {
      tree1 = MarketPanoramaWorkspace() as ReactElement;
      return tree1;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Grab1 />
      </QueryClientProvider>
    );
    const tabs1 = findElement(tree1, (el) => typeof el.props.onChange === "function" && el.props.ariaLabel === "市场全景主视图");
    expect(tabs1).not.toBeNull();
    (tabs1!.props.onChange as (next: string) => void)("mainline");
    expect(replaced.at(-1)).toBe("/theme");

    vi.stubGlobal("window", {
      location: {
        href: "http://localhost/theme?track=trend",
        pathname: "/theme",
        search: "?track=trend",
        hash: "",
      },
      history: {
        replaceState: (_s: unknown, _t: string, next: string) => replaced.push(next),
      },
    });
    navMock.search = "track=trend";
    let tree2: ReactElement | null = null;
    function Grab2() {
      tree2 = MarketPanoramaWorkspace() as ReactElement;
      return tree2;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Grab2 />
      </QueryClientProvider>
    );
    const tabs2 = findElement(tree2, (el) => typeof el.props.onChange === "function" && el.props.ariaLabel === "市场全景主视图");
    expect(tabs2).not.toBeNull();
    (tabs2!.props.onChange as (next: string) => void)("atlas");
    expect(replaced.at(-1)).toBe("/theme?panel=atlas");
  });

  it("P1-7: EchelonWorkspace enables vertical scrolling on mobile viewports (not lg-only)", () => {
    useTerminalStore.setState({
      rollingDays: [{ iso: "2026-12-25", d: "12-25" } as never],
      dayIdx: 0,
      echelonMode: "TODAY",
    });
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <EchelonWorkspace />
      </QueryClientProvider>
    );
    expect(html).toContain("overflow-y-auto");
    expect(html).not.toContain("lg:overflow-y-auto");
  });

  it("P1-8: CycleTimeline and legacy /agent?mode=study preserve job_id and revision on /agent?tab=briefs", () => {
    expect(legacyAgentRedirectUrl({ mode: "study", job: "job-42", version: "3" })).toBe(
      "/agent?tab=briefs&job_id=job-42&revision=3"
    );
    expect(resolveAgentTab(new URLSearchParams("job_id=job-42&revision=3"))).toBe("briefs");
    const timelineSrc = readFileSync(resolve(WEB_SRC, "components/trade/CycleTimeline.tsx"), "utf8");
    expect(timelineSrc).not.toContain('mode: "study"');
    expect(timelineSrc).toContain("job_id:");
  });

  it("P1-9: Cmd+K go-theme navigates to /theme clearing panel/tab/sector, and KlineDrillModal opens even when hideResearch=true", () => {
    const navigate = vi.fn();
    const setActiveView = vi.fn();
    const cmds = buildCnPaletteCommands({
      opticTheme: "midnight",
      navigate,
      setActiveView,
      setChartLayoutMode: vi.fn(),
      setShowRiskSandbox: vi.fn(),
      openDrillModal: vi.fn(),
      toggleOpticTheme: vi.fn(),
      toggleFocusMode: vi.fn(),
      setShortcutsHelpOpen: vi.fn(),
      pushToast: vi.fn(),
    });
    cmds.find((c) => c.id === "go-theme")!.run();
    expect(navigate).toHaveBeenCalledWith("/theme");

    const shellSrc = readFileSync(resolve(WEB_SRC, "components/layout/TerminalShell.tsx"), "utf8");
    expect(shellSrc).toContain("{!hideSymbols && drillModalOpen && <KlineDrillModal />}");
  });
});
