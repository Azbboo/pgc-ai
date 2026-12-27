import React, { isValidElement, type ReactElement } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiTodayPlanDeskPayload } from "@pgc-ai/api-contract";

(globalThis as { React?: typeof React }).React = React;

const navMock = vi.hoisted(() => ({ pathname: "/trade", search: "", push: vi.fn(), replace: vi.fn() }));
const sheetStore = vi.hoisted(() => new Map<string, unknown>());
const apiMock = vi.hoisted(() => ({
  kline: vi.fn(),
  stockKlineMarkers: vi.fn(),
  createMonitorRule: vi.fn(),
}));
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

vi.mock("@/lib/api", () => ({ api: apiMock }));
vi.mock("@/lib/httpClient", async () => {
  const actual = await vi.importActual<typeof import("@/lib/httpClient")>("@/lib/httpClient");
  return { ...actual, request: reqMock };
});

import { todayPlanQuery } from "@/lib/todayPlan";
import { PreviewChart, previewDefaults } from "@/components/modals/PreviewChart";
import { historicalMarkers } from "@/components/workstation/historicalQuote";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";
import { PlanDialog } from "@/components/trade/PlanDialog";
import { PlanReminder } from "@/components/alerts/PlanReminder";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { Plan } from "@/components/trade/journal";
import type { KlineMarkersPayload, UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

const WEB_SRC = resolve(__dirname, "../..");
const HEX32 = /^[0-9a-f]{32}$/;
const BOOK_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const BOOK_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";
const PLAN_A_ID = "1111111111111111111111111111111a";
const PLAN_B_ID = "2222222222222222222222222222222b";
const PLAN_A_VER = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1";
const PLAN_B_VER = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb2";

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

function makeBar(iso: string, c: number, pctChg = 10): UniversalKlineBar {
  return {
    iso, o: c, h: c, l: c, c, prev: c, pctChg, turnoverYi: 12.6, vMult: 1.2,
    ma5: c, ma10: c, ma20: c, ma60: c, bollU: c, bollL: c, dif: 0, dea: 0, macd: 0,
  };
}

function makeQuote(symbol: string, bars: UniversalKlineBar[]): UniversalKlineResponse {
  const last = bars.at(-1) ?? makeBar("2026-12-23", 10, 0);
  return {
    symbol, code: symbol.slice(0, 6), name: "贵州茅台", industry: "白酒",
    period: "day", range: "6m", adj_applied: false, data_origin: "test",
    quote: {
      price: last.c, prevClose: last.prev, open: last.o, high: last.h, low: last.l,
      pctChg: last.pctChg, turnoverYi: last.turnoverYi, volMult: last.vMult,
      ma5: last.ma5, ma10: last.ma10, ma20: last.ma20, ma60: last.ma60,
      dif: last.dif, dea: last.dea, macd: last.macd,
    },
    bars, intraday_bars: [], chip_bins: [], curated: null,
  };
}

function makeFormalPlan(
  planId: string,
  version: string,
  goal: string,
  levels: { low: number | null; high: number | null; stop: number | null; target: number | null },
  savedAt: string
): Plan {
  return {
    id: "book:" + planId,
    symbol: "688981.SH",
    name: "中芯国际",
    goal,
    ...levels,
    status: "跟踪中",
    source: "正式预案",
    saved_at: savedAt,
    version,
    book: {
      plan_id: planId,
      name: "中芯国际",
      version,
      revision: 1,
      generation: 1,
      action: "save",
      recorded_at: savedAt,
      terms: {
        symbol: "688981.SH",
        horizon: "short",
        goal,
        invalidation: "有效跌破防守位",
        primary: 0,
        scenarios: [{ label: "主情景", ...levels, conditions: ["缩量回踩均线"], response: "分批介入" }],
      },
      checks: {},
    },
  };
}

const deskSummary = {
  total: 1, formal_count: 1, watch_count: 0, ai_pending_count: 0, alert_count: 0, auction_ready_count: 0,
};

function makeDeskWithPlanA(planA: Plan): ApiTodayPlanDeskPayload {
  return {
    trade_date: "2026-12-25",
    auction_phase: "CLOSED",
    auction_phase_label: "盘后",
    summary: deskSummary,
    items: [{
      symbol: "688981.SH", name: "中芯国际", industry: "半导体", tier: "formal", origin_label: "正式预案",
      sources: ["formal_plan"], added_at: "2026-12-25T09:10:00+08:00", cur_price: 96.8, cur_pct_chg: 2.35,
      trigger_position: "inside", trigger_label: "观察区内", dist_to_trigger_pct: 0,
      formal_plan_id: planA.id, low: planA.low, high: planA.high, stop: planA.stop, target: planA.target,
      note: planA.goal, book: planA.book as never,
    }],
  };
}

describe("Batch A3 R3 regression suite (3 P0 + 5 P1)", () => {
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
    apiMock.createMonitorRule.mockReset();
    reqMock.mockReset();
    useAuthStore.setState({
      authUser: { user_id: "u-r3", username: "tester_r3", nickname: "R3测试员", role: "user" } as never,
      accessToken: "tok-r3-valid",
    });
    useTerminalStore.setState({
      privacyMode: false, hideSymbols: false, hideResearch: false,
      drillModalOpen: false, klineAdjustMode: "qfq", showKlineMarkers: true, monitorRules: [],
    });
  });

  it("P0-1 & P1-1: historicalMarkers rewrites qfq split prices to unadjusted close (or —) and counts composite 板·真席买 for both zt and lhb", () => {
    const symbol = "600519.SH";
    const asOfDay = "2026-12-23";
    const bars = [makeBar("2026-12-22", 10.0, 10.0), makeBar("2026-12-23", 10.2, 2.0)];
    const quote = makeQuote(symbol, bars);
    // Simulate backend markers returned under future 12-25 2x split (qfq close halved from 10.00 -> 5.00)
    const rawMarkers: KlineMarkersPayload = {
      symbol, name: "贵州茅台", board_limit_pct: 10, bar_count: 3,
      markers: [
        {
          date: "2026-12-22", kind: "lhb_buy", short_label: "板·真席买",
          title: "游资甲 领衔净买 +5200万",
          detail: "2026-12-22 收5.00 (+10.00%) · 涨停上榜 · 头号席位 游资甲(高可信)",
          pct_chg: 10, close: 5.0, top_seat: "游资甲", auth_label: "高可信", auth_grade: "HIGH", net_wan: 5200,
          seats: [{ side: "BUY", seat_name: "拉萨东环", trader_name: "游资甲", role_type: "HOT", buy_wan: 5200, sell_wan: 0, net_wan: 5200, auth_grade: "HIGH", auth_label: "高可信", auth_reason: "主买" }],
        },
        {
          date: "2026-12-25", kind: "zt", short_label: "板", title: "涨停基因（板）",
          detail: "2026-12-25 封死涨停 5.00 (+10.00%) · 成交 12.6亿",
          pct_chg: 10, close: 5.0, top_seat: "", auth_label: "", auth_grade: "", net_wan: 0, seats: [],
        },
      ],
      summary: { zt_count: 2, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "板" },
    };
    client.setQueryData(["preview-events", symbol, "6m", asOfDay], rawMarkers);

    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <PreviewChart
          symbol={symbol} period="day" range="6m" setPeriod={() => {}} setRange={() => {}}
          data={quote} busy={false} failed={false} reload={{ current: () => {} }}
          defaults={previewDefaults()} asOfDay={asOfDay}
        />
      </QueryClientProvider>
    );

    // P1-1: composite 板·真席买 counts as BOTH 1板 and 1龙虎
    expect(html).toContain("1板 / 0炸 / 1龙虎");
    // P0-1: marker detail price rewritten from future-split qfq 5.00 -> unadjusted 10.00
    expect(html).toContain("收10.00");
    expect(html).not.toContain("5.00");
    expect(html).not.toContain("2026-12-25");

    // Missing date in unadjustedBars must blank out qfq price as "—" (never leak 5.00)
    const missingBarRes = (historicalMarkers as (p: KlineMarkersPayload, d: string, b?: UniversalKlineBar[]) => KlineMarkersPayload)(
      rawMarkers,
      asOfDay,
      [makeBar("2026-12-23", 10.2, 2.0)]
    );
    expect(missingBarRes.markers[0].detail).toContain("收—");
    expect(missingBarRes.markers[0].detail).not.toContain("5.00");
  });

  it("P0-2 (race): TodayPlanWorkspace never falls back to Plan A or exposes A edit/reminder/archive while usePlans is pending or errored", () => {
    const planA = makeFormalPlan(PLAN_A_ID, PLAN_A_VER, "新预案A-突破", { low: 95, high: 98.5, stop: 91, target: 113 }, "2026-12-25T09:10:00+08:00");
    client.setQueryData(todayPlanQuery("u-r3", "tok-r3-valid", null).queryKey, makeDeskWithPlanA(planA));
    navMock.pathname = "/trade";
    navMock.search = `tab=plan&focusPlan=book:${PLAN_B_ID}`;

    // 1) usePlans pending (no cached data)
    const htmlPending = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );
    expect(htmlPending).toContain("正在定位指定预案");
    expect(htmlPending).not.toContain("修改正式预案");
    expect(htmlPending).not.toContain("到价提醒");
    expect(htmlPending).not.toContain("归档预案");
    expect(htmlPending).not.toContain(PLAN_A_ID);

    // 2) usePlans returned without Plan B (missing/archived) -> explicit missing prompt, zero fallback to A
    client.setQueryData(["personal-plans", "u-r3", false, true], [planA]);
    const htmlMissing = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );
    expect(htmlMissing).toContain("未找到指定预案");
    expect(htmlMissing).toContain("前往历史归档查看");
    expect(htmlMissing).not.toContain("修改正式预案");
    expect(htmlMissing).not.toContain("归档预案");
  });

  it("P0-2 (switch): clicking same-stock formal plan switcher syncs URL focusPlan to target Plan A", () => {
    const planA = makeFormalPlan(PLAN_A_ID, PLAN_A_VER, "新预案A-突破", { low: 95, high: 98.5, stop: 91, target: 113 }, "2026-12-25T09:10:00+08:00");
    const planB = makeFormalPlan(PLAN_B_ID, PLAN_B_VER, "旧预案B-低吸", { low: 90, high: 92.5, stop: null, target: null }, "2026-12-24T09:10:00+08:00");
    client.setQueryData(todayPlanQuery("u-r3", "tok-r3-valid", null).queryKey, makeDeskWithPlanA(planA));
    client.setQueryData(["personal-plans", "u-r3", false, true], [planA, planB]);
    navMock.pathname = "/trade";
    navMock.search = `tab=plan&focusPlan=book:${PLAN_B_ID}`;
    vi.stubGlobal("window", {
      location: {
        href: `http://localhost/trade?tab=plan&focusPlan=book:${PLAN_B_ID}`,
        pathname: "/trade",
        search: `?tab=plan&focusPlan=book:${PLAN_B_ID}`,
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

    const detail = findElement(captured, (el) => typeof el.props.onSelectPlan === "function");
    expect(detail).not.toBeNull();
    (detail!.props.onSelectPlan as (id: string) => void)(planA.id);
    expect(navMock.replace).toHaveBeenCalled();
    const nextUrl = String(navMock.replace.mock.calls.at(-1)?.[0] ?? "");
    expect(decodeURIComponent(nextUrl)).toContain(`focusPlan=${planA.id}`);
    expect(nextUrl).not.toContain(PLAN_B_ID);
  });

  it("P0-3: explicit actual-book deep link overrides persisted paper mode on focusStock, and TradeWorkspace avoids sticky override resurrection", () => {
    // 1) Persisted paper mode on focusStock=688981.SH + persisted BOOK_B -> re-entering with ?focusStock=688981.SH&book=BOOK_A must hit actual/BOOK_A on frame 1
    sheetStore.set("cn-holding/688981.SH/account", "paper");
    sheetStore.set("cn-book", BOOK_B);
    navMock.pathname = "/trade";
    navMock.search = `tab=positions&focusStock=688981.SH&book=${BOOK_A}`;

    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TradeWorkspace />
      </QueryClientProvider>
    );
    const keys = client
      .getQueryCache()
      .getAll()
      .map((q) => q.queryKey)
      .filter((k) => k[0] === "trade-journal");
    expect(keys.some((k) => k[2] === "actual" && k[3] === BOOK_A)).toBe(true);
    expect(keys.some((k) => k[2] === "paper")).toBe(false);

    // 2) Source check: sticky `override.forUrl === urlBook` state replaced with synchronous pendingBookRef cleared on URL change
    const tradeSrc = readFileSync(resolve(WEB_SRC, "components/trade/TradeWorkspace.tsx"), "utf8");
    expect(tradeSrc).not.toContain("const [override, setOverride]");
    expect(tradeSrc).toContain("pendingBookRef.current.fromUrl !== urlBook");
  });

  it("P1-2 & P1-5: Plan B with null stop/target never borrows Plan A's 91/113 levels and PlanReminder submits legal 32-hex plan_id & version", async () => {
    expect(HEX32.test(PLAN_A_ID)).toBe(true);
    expect(HEX32.test(PLAN_B_ID)).toBe(true);
    expect(HEX32.test(PLAN_A_VER)).toBe(true);
    expect(HEX32.test(PLAN_B_VER)).toBe(true);

    const planA = makeFormalPlan(PLAN_A_ID, PLAN_A_VER, "新预案A-突破", { low: 95, high: 98.5, stop: 91, target: 113 }, "2026-12-25T09:10:00+08:00");
    const planB = makeFormalPlan(PLAN_B_ID, PLAN_B_VER, "旧预案B-仅设观察区", { low: 90, high: 92.5, stop: null, target: null }, "2026-12-24T09:10:00+08:00");
    client.setQueryData(todayPlanQuery("u-r3", "tok-r3-valid", null).queryKey, makeDeskWithPlanA(planA));
    client.setQueryData(["personal-plans", "u-r3", false, true], [planA, planB]);
    navMock.pathname = "/trade";
    navMock.search = `tab=plan&focusPlan=book:${PLAN_B_ID}`;

    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <TodayPlanWorkspace embedded />
      </QueryClientProvider>
    );
    // P1-2: B's empty stop & target render as "—" and NEVER borrow A's 91.00 / 113.00
    expect(html).toContain("观察 90.00–92.50");
    expect(html).toContain("防守 —");
    expect(html).toContain("目标 —");
    expect(html).not.toContain("防守 91.00");
    expect(html).not.toContain("目标 113.00");

    // P1-5: actually invoke PlanReminder submission on Plan B and verify legal 32-hex plan_id & plan_version payload
    apiMock.createMonitorRule.mockResolvedValue({ rule_id: "r-b1" });
    let reminderTree: ReactElement | null = null;
    function GrabReminder() {
      reminderTree = PlanReminder({ plan: planB }) as ReactElement;
      return reminderTree;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <GrabReminder />
      </QueryClientProvider>
    );
    const submitBtn = findElement(
      reminderTree,
      (el) => el.type === "button" && typeof el.props.onClick === "function" && String(el.props.children ?? "").includes("确认添加提醒")
    );
    expect(submitBtn).not.toBeNull();
    await (submitBtn!.props.onClick as () => Promise<void>)();
    expect(apiMock.createMonitorRule).toHaveBeenCalledWith(
      "tok-r3-valid",
      expect.objectContaining({
        symbol: "688981.SH",
        threshold: 90,
        plan_link: { plan_id: PLAN_B_ID, plan_version: PLAN_B_VER, field: "low", confirmed: true },
      })
    );

    // P1-5: actually invoke PlanDialog edit commit on Plan B and verify legal 32-hex plan_id & null stop/target
    reqMock.mockResolvedValue({ ok: true });
    let dialogTree: ReactElement | null = null;
    function GrabDialog() {
      dialogTree = PlanDialog({ plan: planB, preview: true, close: () => {} }) as ReactElement;
      return dialogTree;
    }
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Dialog.Root open>
          <GrabDialog />
        </Dialog.Root>
      </QueryClientProvider>
    );
    const confirmSaveBtn = findElement(
      dialogTree,
      (el) => el.type === "button" && typeof el.props.onClick === "function" && String(el.props.children ?? "").includes("确认保存预案")
    );
    expect(confirmSaveBtn).not.toBeNull();
    (confirmSaveBtn!.props.onClick as () => void)();
    await new Promise((r) => setTimeout(r, 0));
    expect(reqMock).toHaveBeenCalledWith(
      "/user/plans",
      expect.objectContaining({ method: "POST", token: "tok-r3-valid" })
    );
    const sentBody = JSON.parse(String((reqMock.mock.calls.at(-1)?.[1] as { body?: string })?.body ?? "{}"));
    expect(sentBody.event.plan_id).toBe(PLAN_B_ID);
    expect(HEX32.test(sentBody.event.plan_id)).toBe(true);
    expect(sentBody.event.action).toBe("save");
    expect(sentBody.event.terms.scenarios[0].stop).toBeNull();
    expect(sentBody.event.terms.scenarios[0].target).toBeNull();
  });

  it("P1-3: CompactWatchTools hides K-line drill when hideSymbols=true while keeping it under hideResearch-only", () => {
    const src = readFileSync(resolve(WEB_SRC, "components/layout/CompactWatchTools.tsx"), "utf8");
    expect(src).toContain("s.hideSymbols");
    expect(src).toContain("{!hideSymbols && (");
    expect(src).not.toContain("hideResearch");
  });
});
