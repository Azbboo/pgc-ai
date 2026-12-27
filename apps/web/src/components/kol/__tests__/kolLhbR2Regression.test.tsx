import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientContext, QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { reviewApi } from "@/lib/reviewApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  DragonTigerSection,
  DragonTigerStockItem,
  HotmoneyReviewPayload,
  KlineMarkersPayload,
  RollingDayPulse,
  SeatLeaderboardPayload,
  StockHoldingsPayload,
  TraderHoldingsPayload,
} from "@/types/terminal";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { DragonTigerPanel } from "@/components/deduction/DragonTigerPanel";
import { HotmoneyHoldingsPanel } from "@/components/deduction/HotmoneyHoldingsPanel";
import { SeatLeaderboardPanel } from "@/components/deduction/SeatLeaderboardPanel";
import { KlineMarkerCard } from "@/components/workstation/KlineMarkerCard";

(globalThis as unknown as { React: typeof React }).React = React;

const { search, setFilters, routerPush, routerReplace } = vi.hoisted(() => ({
  search: new URLSearchParams(),
  setFilters: vi.fn(),
  routerPush: vi.fn(),
  routerReplace: vi.fn(),
}));

const rt = vi.hoisted(() => {
  type EffectRec = { deps?: unknown[]; run: () => void | (() => void); cleanup?: () => void };
  interface Fiber {
    st: unknown[]; rf: Array<{ current: unknown }>; mm: Array<{ deps?: unknown[]; val: unknown }>;
    ef: Array<EffectRec | undefined>; pending: Array<{ idx: number; run: () => void | (() => void) }>;
    sc: number; rc: number; mc: number; ec: number; unsubs: Array<() => void>;
  }
  const makeFiber = (): Fiber => ({ st: [], rf: [], mm: [], ef: [], pending: [], sc: 0, rc: 0, mc: 0, ec: 0, unsubs: [] });
  return {
    on: false,
    forcePlaceholder: false,
    activeClient: null as QueryClient | null,
    cur: makeFiber(),
    makeFiber,
    depsChanged(prev?: unknown[], next?: unknown[]) {
      return !prev || !next || prev.length !== next.length || next.some((v, i) => !Object.is(v, prev[i]));
    },
    refSlot<T>(init: T) {
      const f = this.cur;
      const i = f.rc++;
      if (!(i in f.rf)) f.rf[i] = { current: init };
      return f.rf[i] as { current: T };
    },
    beginFiber(f: Fiber) {
      this.cur = f;
      f.sc = 0; f.rc = 0; f.mc = 0; f.ec = 0; f.pending = [];
    },
    flushFiber(f: Fiber) {
      for (const p of f.pending.splice(0)) {
        const rec = f.ef[p.idx];
        rec?.cleanup?.();
        const cleanup = p.run();
        if (rec) rec.cleanup = typeof cleanup === "function" ? cleanup : undefined;
      }
    },
    unmountFiber(f: Fiber) {
      for (const rec of f.ef) { rec?.cleanup?.(); if (rec) rec.cleanup = undefined; }
      for (const u of f.unsubs.splice(0)) u();
    },
  };
});

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  const useSyncExternalStore = (_sub: unknown, read: () => unknown) => read();
  const useState = <T,>(init: T | (() => T)) => {
    if (!rt.on) return actual.useState(init);
    const f = rt.cur;
    const i = f.sc++;
    if (!(i in f.st)) f.st[i] = typeof init === "function" ? (init as () => T)() : init;
    return [f.st[i] as T, (v: T | ((p: T) => T)) => { f.st[i] = typeof v === "function" ? (v as (p: T) => T)(f.st[i] as T) : v; }] as const;
  };
  const useRef = <T,>(init: T) => (rt.on ? rt.refSlot(init) : actual.useRef(init));
  const useMemo = <T,>(fn: () => T, deps?: unknown[]) => {
    if (!rt.on) return actual.useMemo(fn, deps ?? []);
    const f = rt.cur;
    const i = f.mc++;
    if (!f.mm[i] || rt.depsChanged(f.mm[i].deps, deps)) f.mm[i] = { deps, val: fn() };
    return f.mm[i].val as T;
  };
  const useEffect = (fn: () => void | (() => void), deps?: unknown[]) => {
    if (!rt.on) return actual.useEffect(fn, deps);
    const f = rt.cur;
    const i = f.ec++;
    const prev = f.ef[i];
    if (!prev || rt.depsChanged(prev.deps, deps)) {
      f.ef[i] = { deps, run: fn, cleanup: prev?.cleanup };
      f.pending.push({ idx: i, run: fn });
    }
  };
  const useCallback = <T extends (...a: never[]) => unknown>(fn: T) => fn;
  const useId = () => (rt.on ? ":r2:" : actual.useId());
  const useContext = <T,>(ctx: React.Context<T>) => {
    if (rt.on && rt.activeClient && (ctx as unknown) === QueryClientContext) return rt.activeClient as unknown as T;
    if (rt.on) return (ctx as unknown as { _currentValue?: T })._currentValue as T;
    return actual.useContext(ctx);
  };
  const patched = { ...actual, useSyncExternalStore, useState, useRef, useMemo, useEffect, useLayoutEffect: useEffect, useCallback, useId, useContext };
  return { ...patched, default: patched };
});

vi.mock("zustand", async () => {
  const actual = await vi.importActual<typeof import("zustand")>("zustand");
  type Bound = ((sel?: (s: unknown) => unknown) => unknown) & { getState: () => unknown };
  const wrap = (store: Bound) =>
    Object.assign((sel?: (s: unknown) => unknown) => (rt.on ? (sel ? sel(store.getState()) : store.getState()) : store(sel)), store);
  return {
    ...actual,
    create: (init?: unknown) => (init ? wrap(actual.create(init as never) as unknown as Bound) : (fn: unknown) => wrap(actual.create(fn as never) as unknown as Bound)),
  };
});

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: routerPush, replace: routerReplace }), useSearchParams: () => search }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => React.createElement("a", { href, ...rest }, children) }));
vi.mock("@radix-ui/react-tooltip", () => {
  const Pass = ({ children }: { children?: React.ReactNode }) => React.createElement(React.Fragment, null, children);
  return { Provider: Pass, Root: Pass, Trigger: Pass, Portal: Pass, Content: () => null, Arrow: () => null };
});
vi.mock("@radix-ui/react-dialog", () => {
  const Pass = ({ children, open }: { children?: React.ReactNode; open?: boolean }) => (open === false ? null : React.createElement(React.Fragment, null, children));
  const Trigger = ({ children, asChild, ...rest }: { children?: React.ReactNode; asChild?: boolean }) =>
    asChild ? React.createElement(React.Fragment, null, children) : React.createElement("button", { type: "button", ...rest }, children);
  return { Root: Pass, Trigger, Portal: Pass, Overlay: () => null, Content: Pass, Title: Pass, Description: Pass, Close: Pass };
});
vi.mock("@/components/theme/discoveryRoute", async (load) => ({ ...(await load<typeof import("@/components/theme/discoveryRoute")>()), setFilters }));

vi.mock("@tanstack/react-query", async () => {
  const actual = await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return {
    ...actual,
    useQueryClient: () => rt.activeClient ?? actual.useQueryClient(),
    useQuery: (opts: { queryKey: unknown[]; queryFn?: () => Promise<unknown>; enabled?: boolean; staleTime?: number }) => {
      const qc = rt.activeClient;
      if (!rt.on || !qc) {
        const res = actual.useQuery(opts as never);
        return rt.forcePlaceholder ? { ...res, isPlaceholderData: true } : res;
      }
      const f = rt.cur;
      const obsRef = rt.refSlot<QueryObserver<unknown, Error, unknown, unknown, unknown[]> | null>(null);
      const keyRef = rt.refSlot<string>("");
      const keyStr = JSON.stringify(opts.queryKey);
      if (!obsRef.current || keyRef.current !== keyStr) {
        obsRef.current?.destroy();
        obsRef.current = new QueryObserver(qc, { queryKey: opts.queryKey, queryFn: opts.queryFn, enabled: opts.enabled ?? true, staleTime: opts.staleTime, retry: false });
        keyRef.current = keyStr;
        const unsub = obsRef.current.subscribe(() => {});
        f.unsubs.push(() => { unsub(); obsRef.current?.destroy(); });
      }
      const snap = obsRef.current.getCurrentResult();
      return rt.forcePlaceholder ? { ...snap, isPlaceholderData: true } : snap;
    },
  };
});

const PREV_DAY = "2026-12-24";
const DAY = "2026-12-25";

function makeStock(idx: number): DragonTigerStockItem {
  const code = String(idx).padStart(6, "0");
  return {
    symbol: `${code}.SZ`, code, name: `标的${idx}`, industry: "软件", close: 15, pct_chg: 9.9,
    turnover_rate: 12, amount_yi: 8, lhb_buy_yi: 1.2, lhb_sell_yi: 0.2, lhb_net_yi: 1.0 - idx * 0.001,
    lhb_ratio_pct: 18, lhb_amount_yi: 1.4, reason: "涨幅偏离", has_seats: true, category: "hotmoney",
    structure_tag: "高可信游资主攻", structure_tone: "up", verdict: "主力买进",
    hot_money_tags: ["真·开源西大街 +5000万"], inst_net_wan: 0, lasa_buy_wan: 0, lasa_seat_count: 0,
    high_conf_hot_count: 1, suspect_seat_count: 0, quant_seat_count: 0, spoof_warning: "", buy_seats: [], sell_seats: [],
  };
}

function makePanoramic(tradeDate: string, stocks: DragonTigerStockItem[]): HotmoneyReviewPayload {
  return {
    trade_date: tradeDate,
    emotion_header: { stage_key: "ice", stage_label: "冰点", temperature: 10, pulse_metrics: { max_board: 4 }, cycle_15d: [] },
    mainline_and_height: { mainlines: [], height_battle: { space_dragons: [], ladder_gaps: [] } },
    noodle_warnings: { noodle_stats: { broken_count: 0, dt_count: 0 }, loss_summary: "", limit_downs_and_nukes: [], broken_boards: [], deep_retrace_traps: [] },
    dragon_tiger: {
      data_date: tradeDate, has_seat_detail: true, listed_stocks: stocks, active_traders: [],
      summary_stats: { total_stocks: stocks.length, hotmoney_buy_stocks: stocks.length, inst_buy_stocks: 0, lasa_warn_stocks: 0, suspect_warn_stocks: 0, active_traders_count: 0, high_conf_traders_count: 0 },
    },
  } as unknown as HotmoneyReviewPayload;
}

function textOf(node: React.ReactNode): string {
  return React.Children.toArray(node).map((c) => (React.isValidElement<{ children?: React.ReactNode }>(c) ? textOf(c.props.children) : String(c ?? ""))).join("");
}

/** Fiber-keyed React runtime mount harness: executes real hooks, dep-tracked effects, element ref callbacks, and unmount cleanups. */
function mountRuntime<P extends object>(Comp: (props: P) => React.ReactNode, initialProps: P, qc: QueryClient) {
  const fibers = new Map<string, ReturnType<typeof rt.makeFiber>>();
  let curProps = initialProps;
  const buttons: Array<{ label: string; aria?: string; onClick?: () => void }> = [];
  const inputs: Array<{ aria?: string; placeholder?: string; onChange?: (e: { target: { value: string } }) => void }> = [];
  const liNodes = new Map<string, { scrollIntoView: ReturnType<typeof vi.fn> }>();

  function walk(node: React.ReactNode, path: string, seen: Set<string>): void {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) { node.forEach((c, i) => walk(c, `${path}[${i}]`, seen)); return; }
    if (!React.isValidElement(node)) return;
    const { type, props } = node as React.ReactElement<Record<string, unknown> & { children?: React.ReactNode }>;
    const keyPart = node.key != null ? `:${String(node.key)}` : "";
    if (type === "button") buttons.push({ label: textOf(props.children), aria: props["aria-label"] as string | undefined, onClick: props.onClick as (() => void) | undefined });
    else if (type === "input") inputs.push({ aria: props["aria-label"] as string | undefined, placeholder: props.placeholder as string | undefined, onChange: props.onChange as ((e: { target: { value: string } }) => void) | undefined });
    else if (type === "li" && typeof props.ref === "function") {
      const key = String(node.key ?? "");
      let el = liNodes.get(key);
      if (!el) { el = { scrollIntoView: vi.fn() }; liNodes.set(key, el); }
      (props.ref as (el: unknown) => void)(el);
    }
    if (typeof type === "function") {
      const fKey = `${path}/${type.name || "Fn"}${keyPart}`;
      seen.add(fKey);
      let fiber = fibers.get(fKey);
      if (!fiber) { fiber = rt.makeFiber(); fibers.set(fKey, fiber); }
      const prev = rt.cur;
      rt.beginFiber(fiber);
      const child = (type as (p: Record<string, unknown>) => React.ReactNode)(props);
      rt.cur = prev;
      walk(child, fKey, seen);
      return;
    }
    if (props?.children) walk(props.children, `${path}/${String(type)}${keyPart}`, seen);
  }

  return {
    render(nextProps?: P) {
      if (nextProps) curProps = nextProps;
      buttons.length = 0; inputs.length = 0;
      const seen = new Set<string>(["root"]);
      rt.on = true; rt.activeClient = qc;
      try {
        let rf = fibers.get("root");
        if (!rf) { rf = rt.makeFiber(); fibers.set("root", rf); }
        rt.beginFiber(rf);
        walk(Comp(curProps), "root", seen);
        for (const [k, f] of Array.from(fibers.entries())) { if (!seen.has(k)) { rt.unmountFiber(f); fibers.delete(k); } }
        for (const f of fibers.values()) rt.flushFiber(f);
      } finally { rt.on = false; }
      return {
        click(match: string) {
          const hit = buttons.find((b) => b.aria === match || b.label.includes(match));
          if (!hit?.onClick) throw new Error(`Button not found: ${match}`);
          hit.onClick();
        },
        changeInput(match: string, value: string) {
          const hit = inputs.find((inp) => inp.aria?.includes(match) || inp.placeholder?.includes(match));
          if (!hit?.onChange) throw new Error(`Input not found: ${match}`);
          hit.onChange({ target: { value } });
        },
        liNodes,
      };
    },
    unmount() {
      rt.on = true; rt.activeClient = qc;
      try { for (const f of fibers.values()) rt.unmountFiber(f); fibers.clear(); } finally { rt.on = false; }
    },
  };
}

let client: QueryClient;

beforeEach(() => {
  vi.clearAllMocks();
  rt.on = false; rt.forcePlaceholder = false;
  for (const k of Array.from(search.keys())) search.delete(k);
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  rt.activeClient = client;
  useAuthStore.setState({ authUser: { user_id: "u-r2", username: "r2", role: "member", display_name: "R2" }, accessToken: "tok" });
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(),
    activeView: "review",
    rollingDays: [{ iso: PREV_DAY, ceil: 3 } as RollingDayPulse, { iso: DAY, ceil: 4 } as RollingDayPulse],
    dayIdx: 1,
    sopPicks: [],
  });
});

afterEach(() => {
  vi.useRealTimers();
  client.clear();
  rt.activeClient = null;
  rt.forcePlaceholder = false;
  vi.restoreAllMocks();
});

describe("PGC-S65 Phase 2 R2 回归测试（5 项 P1 全覆盖）", () => {
  it("P1-1: 切日占位加载态 inert 不锁住 HotmoneyWorkbar 主切换，且持仓/胜率子页均具日期返回日历与导出", () => {
    const stocks = [makeStock(1)];
    client.setQueryData(["review", "cycle", PREV_DAY], makePanoramic(DAY, stocks));
    search.set("tab", "hotmoney"); search.set("sub", "lhb"); search.set("day", PREV_DAY);
    rt.forcePlaceholder = true;

    const spy = vi.spyOn(React, "createElement");
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><DeductionWorkspace /></QueryClientProvider>);
    const deskTag = html.match(/<div[^>]*data-hotmoney-desk=""[^>]*>/)?.[0] ?? "";
    expect(deskTag).not.toContain("inert");
    expect(html.indexOf('data-lhb-body=""')).toBeGreaterThan(html.indexOf('aria-label="游资龙虎榜视图"'));
    const overviewBtn = spy.mock.calls.find(([t, p]) => t === "button" && (p as { "aria-label"?: string })?.["aria-label"] === "复盘简报");
    expect(overviewBtn).toBeDefined();
    (overviewBtn![1] as { onClick: () => void }).onClick();
    expect(setFilters).toHaveBeenCalledWith(expect.objectContaining({ tab: "overview" }));
    spy.mockRestore();

    rt.forcePlaceholder = false;
    client.setQueryData(["review", "cycle", PREV_DAY], makePanoramic(PREV_DAY, stocks));
    for (const sub of ["holdings", "seats"] as const) {
      search.set("sub", sub);
      const subHtml = renderToStaticMarkup(<QueryClientProvider client={client}><DeductionWorkspace /></QueryClientProvider>);
      const navMatch = subHtml.match(/<nav aria-label="游资龙虎榜视图"[\s\S]*?<\/nav>/)?.[0] ?? "";
      expect(navMatch).toContain("返回日历");
      expect(navMatch).toContain('aria-label="导出复盘战报"');
    }
  });

  it("P1-2: 同挂载实例从 12-25 跨日深链到 12-24 带 symbol=002439.SZ 时保留 symbol 不被误清", () => {
    const stocks = [makeStock(2439)];
    client.setQueryData(["review", "cycle", DAY], makePanoramic(DAY, stocks));
    client.setQueryData(["review", "cycle", PREV_DAY], makePanoramic(PREV_DAY, stocks));

    search.set("tab", "overview");
    const m = mountRuntime(() => <DeductionWorkspace />, {}, client);
    m.render();
    setFilters.mockClear();

    search.set("tab", "hotmoney"); search.set("sub", "daily"); search.set("day", PREV_DAY); search.set("symbol", "002439.SZ");
    const r2 = m.render();
    expect(setFilters).not.toHaveBeenCalledWith(expect.objectContaining({ symbol: null }));

    r2.click("返回日历");
    expect(setFilters).toHaveBeenCalledWith({ day: null, date: null, cutoff: null, camp: null, flag: null, symbol: null });
    m.unmount();
  });

  it("P1-3: 固定历史日历 12-24 时点击最新日 12-25 龙虎标记仍显式带 day=2026-12-25 且复盘页展示 12-25", () => {
    useTerminalStore.setState({ dayIdx: 0 });
    const payload: KlineMarkersPayload = {
      symbol: "002439.SZ", name: "启明星辰", board_limit_pct: 10, bar_count: 30,
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "龙虎" },
      markers: [{ date: DAY, kind: "lhb_buy", short_label: "龙虎买", title: "游资买", detail: "详情", pct_chg: 9.9, close: 20, top_seat: "开源", auth_label: "真席", auth_grade: "HIGH", net_wan: 5000, seats: [] }],
    };
    // Render with active runtime store snapshot so latestIso === DAY (2026-12-25) while calendar dayIdx === 0 (12-24)
    rt.on = true;
    const cardHtml = (() => {
      try {
        return renderToStaticMarkup(<KlineMarkerCard inline payload={payload} selectedMarker={payload.markers[0]} onSelectMarker={vi.fn()} />);
      } finally {
        rt.on = false;
      }
    })();
    expect(cardHtml).toContain(`/review?tab=hotmoney&amp;sub=daily&amp;day=${DAY}&amp;symbol=002439.SZ`);

    client.setQueryData(["review", "cycle", DAY], makePanoramic(DAY, [makeStock(2439)]));
    search.set("tab", "hotmoney"); search.set("sub", "daily"); search.set("day", DAY); search.set("symbol", "002439.SZ");
    const reviewHtml = renderToStaticMarkup(<QueryClientProvider client={client}><DeductionWorkspace /></QueryClientProvider>);
    expect(reviewHtml).toContain(`${DAY} · 返回日历`);
    expect(reviewHtml).not.toContain(`${PREV_DAY} · 返回日历`);
  });

  it("P1-4: DragonTigerPanel 在 <1400px 显示筛选入口并收起次级标签，确保 1280px 搜索框零裁切", () => {
    const data: DragonTigerSection = makePanoramic(DAY, [makeStock(1)]).dragon_tiger;
    const html = renderToStaticMarkup(
      <DragonTigerPanel hotmoneySub="lhb" onChangeSub={vi.fn()} data={data} historical={false} sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />
    );
    expect(html).toContain("min-[1400px]:hidden");
    expect(html).toContain("min-[1400px]:inline-flex");
  });

  it("P1-5a: 真实挂载 101 行 DragonTigerPanel 命中尾部第 101 行时真实触发 scrollIntoView", () => {
    const rows101 = Array.from({ length: 101 }, (_, i) => makeStock(i + 1));
    const data: DragonTigerSection = makePanoramic(DAY, rows101).dragon_tiger;
    const m = mountRuntime(
      () => <DragonTigerPanel hotmoneySub="lhb" onChangeSub={vi.fn()} data={data} historical={false} sopPicks={[]} initialSymbol="000101.SZ" onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />,
      {},
      client
    );
    const out = m.render();
    expect(out.liNodes.get("000101.SZ")?.scrollIntoView).toHaveBeenCalledWith({ block: "nearest", inline: "nearest" });
    expect(out.liNodes.get("000001.SZ")?.scrollIntoView).not.toHaveBeenCalled();
    m.unmount();
  });

  it("P1-5b: 真实挂载 HotmoneyHoldingsPanel 验证 250ms 防抖、切视图 0 空请求、卸载清理 timer", () => {
    vi.useFakeTimers();
    const stockSpy = vi.spyOn(reviewApi, "stockHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, items: [], total: 0,
    } as StockHoldingsPayload);
    const traderSpy = vi.spyOn(reviewApi, "traderHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, items: [], total: 0,
    } as TraderHoldingsPayload);
    vi.spyOn(reviewApi, "seatLeaderboard").mockResolvedValue({ days: 30, actual_days: 30, group_by: "trader", verified_only: true, items: [], total: 0 } as SeatLeaderboardPayload);

    const m = mountRuntime(() => <HotmoneyHoldingsPanel hotmoneySub="holdings" onChangeSub={vi.fn()} sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />, {}, client);
    const r0 = m.render();
    expect(stockSpy).toHaveBeenCalledTimes(1);
    expect(traderSpy).toHaveBeenCalledTimes(0);

    r0.changeInput("搜股票", "章盟主");
    const r1 = m.render();
    vi.advanceTimersByTime(100);
    r1.click("游资组合");
    const r2 = m.render();
    vi.advanceTimersByTime(400);

    expect(stockSpy).toHaveBeenCalledTimes(1);
    expect(traderSpy).toHaveBeenCalledTimes(1);
    expect(traderSpy).toHaveBeenCalledWith(expect.objectContaining({ search: "章盟主" }));

    r2.changeInput("搜股票", "彩田路");
    m.render();
    vi.advanceTimersByTime(100);
    m.unmount();
    vi.advanceTimersByTime(500);
    expect(traderSpy).toHaveBeenCalledTimes(1);
  });

  it("P1-5c: 真实挂载持仓榜(limit=120)与胜率榜(limit=60)共享 QueryClient 验证键隔离及失效/过期均触发 +1 刷新", async () => {
    vi.useFakeTimers();
    const seatSpy = vi.spyOn(reviewApi, "seatLeaderboard").mockResolvedValue({ days: 30, actual_days: 30, group_by: "trader", verified_only: true, items: [], total: 0 } as SeatLeaderboardPayload);
    vi.spyOn(reviewApi, "stockHoldingsRanking").mockResolvedValue({
      days: 20, actual_days: 20, latest_trade_date: DAY, scope: "hotmoney", mode: "calibrated", include_suspected_exit: false, items: [], total: 0,
    } as StockHoldingsPayload);

    const mHoldings = mountRuntime(() => <HotmoneyHoldingsPanel hotmoneySub="holdings" onChangeSub={vi.fn()} sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />, {}, client);
    const mSeats = mountRuntime(() => <SeatLeaderboardPanel hotmoneySub="seats" onChangeSub={vi.fn()} onSelectStock={vi.fn()} />, {}, client);
    mHoldings.render();
    mSeats.render();
    await vi.advanceTimersByTimeAsync(20);

    const keys = client.getQueryCache().getAll().map((q) => q.queryKey);
    expect(keys.some((k) => k[0] === "review" && k[1] === "seats" && k.at(-1) === 120)).toBe(true);
    expect(keys.some((k) => k[0] === "review" && k[1] === "seats" && k.at(-1) === 60)).toBe(true);
    expect(seatSpy).toHaveBeenCalledTimes(2);

    const inv = client.invalidateQueries({ queryKey: ["review", "seats"] });
    await vi.advanceTimersByTimeAsync(20);
    await inv;
    expect(seatSpy).toHaveBeenCalledTimes(4);

    mHoldings.unmount();
    mSeats.unmount();
    await vi.advanceTimersByTimeAsync(65_000);
    const mHoldings2 = mountRuntime(() => <HotmoneyHoldingsPanel hotmoneySub="holdings" onChangeSub={vi.fn()} sopPicks={[]} onSelectStock={vi.fn()} onAddToPlan={vi.fn()} />, {}, client);
    const mSeats2 = mountRuntime(() => <SeatLeaderboardPanel hotmoneySub="seats" onChangeSub={vi.fn()} onSelectStock={vi.fn()} />, {}, client);
    mHoldings2.render();
    mSeats2.render();
    await vi.advanceTimersByTimeAsync(20);
    expect(seatSpy).toHaveBeenCalledTimes(6);

    mHoldings2.unmount();
    mSeats2.unmount();
  });
});
