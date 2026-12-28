import React from "react";
import { QueryClient, QueryClientContext } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readTheme } from "@/components/theme/discoveryRoute";
import { useThemeSearch } from "@/components/theme/useThemeSearch";
import { ThemeRadarWorkstation } from "@/components/theme/ThemeRadarWorkstation";
import { ThemeSectorSidebar } from "@/components/theme/ThemeSectorSidebar";
import { ThemeHotLiveStrip } from "@/components/theme/ThemeHotLiveStrip";
import { themeHotLiveQueryKey } from "@/lib/liveEnrichmentApi";

(globalThis as unknown as { React: typeof React }).React = React;

const { rt, routerPushSpy } = vi.hoisted(() => {
  type EffectRec = { deps?: unknown[]; run: () => void | (() => void); cleanup?: () => void };
  interface Fiber {
    st: unknown[]; rf: Array<{ current: unknown }>; mm: Array<{ deps?: unknown[]; val: unknown }>;
    ef: Array<EffectRec | undefined>; pending: Array<{ idx: number; run: () => void | (() => void) }>;
    sc: number; rc: number; mc: number; ec: number;
  }
  const makeFiber = (): Fiber => ({ st: [], rf: [], mm: [], ef: [], pending: [], sc: 0, rc: 0, mc: 0, ec: 0 });
  return {
    routerPushSpy: vi.fn(),
    rt: {
      on: false,
      client: null as QueryClient | null,
      cur: makeFiber(),
      makeFiber,
      depsChanged(a?: unknown[], b?: unknown[]) {
        return !a || !b || a.length !== b.length || b.some((v, i) => !Object.is(v, a[i]));
      },
      begin(f: Fiber) {
        this.cur = f;
        f.sc = 0; f.rc = 0; f.mc = 0; f.ec = 0; f.pending = [];
      },
      flush(f: Fiber) {
        for (const p of f.pending.splice(0)) {
          const rec = f.ef[p.idx];
          rec?.cleanup?.();
          const cleanup = p.run();
          if (rec) rec.cleanup = typeof cleanup === "function" ? cleanup : undefined;
        }
      },
      unmount(f: Fiber) {
        for (const rec of f.ef) { rec?.cleanup?.(); if (rec) rec.cleanup = undefined; }
      },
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
  const useRef = <T,>(init: T) => {
    if (!rt.on) return actual.useRef(init);
    const f = rt.cur;
    const i = f.rc++;
    if (!(i in f.rf)) f.rf[i] = { current: init };
    return f.rf[i] as { current: T };
  };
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
  const useContext = <T,>(ctx: React.Context<T>) => {
    if (rt.on && rt.client && (ctx as unknown) === QueryClientContext) return rt.client as unknown as T;
    return actual.useContext(ctx);
  };
  const patched = { ...actual, useSyncExternalStore, useState, useRef, useMemo, useEffect, useLayoutEffect: useEffect, useCallback, useContext };
  return { ...patched, default: patched };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: routerPushSpy, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

vi.mock("@tanstack/react-query", async () => {
  const actual = await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return {
    ...actual,
    useQueryClient: () => rt.client ?? actual.useQueryClient(),
    useQuery: (opts: { queryKey: unknown[] }) => {
      const data = rt.client?.getQueryData(opts.queryKey);
      return { data, isPending: data === undefined, isFetching: false, isError: false, isPlaceholderData: false, refetch: vi.fn() };
    },
    useInfiniteQuery: (opts: { queryKey: unknown[] }) => {
      const data = rt.client?.getQueryData(opts.queryKey);
      return {
        data,
        isPending: data === undefined,
        isFetching: false,
        isFetchingNextPage: false,
        isError: false,
        isRefetchError: false,
        isPlaceholderData: false,
        hasNextPage: false,
        refetch: vi.fn(),
        fetchNextPage: vi.fn(),
      };
    },
  };
});

vi.mock("@/stores/useTerminalStore", () => ({
  useTerminalStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({
      places: {},
      targetThemeQuery: null,
      consumeTargetThemeQuery: vi.fn(),
      selectStock: vi.fn(),
      openStockContextMenu: vi.fn(),
    }),
  useAuthStore: (sel: (s: Record<string, unknown>) => unknown) => sel({ authUser: { user_id: "u1" } }),
}));

vi.mock("@/components/theme/useSectorActions", () => ({ useSectorActions: () => ({ handleAddWatchlist: vi.fn(), handleAddBattlePlan: vi.fn() }) }));
vi.mock("@/components/theme/StyleDrawer", () => ({ StyleDrawer: () => null }));
vi.mock("@/components/theme/SectorDossier", () => ({ SectorDossier: () => null }));
vi.mock("@/components/theme/ThemeTrendCapitalCharts", () => ({ ThemeTrendCapitalCharts: () => null }));
vi.mock("@/components/theme/ThemeConstituentsPanel", () => ({ ThemeConstituentsPanel: () => null }));
vi.mock("@/components/theme/ThemeEvidence", () => ({ ThemeCapital: () => null, ThemeEvidence: () => null, ThemeHeading: () => null }));
vi.mock("@/components/theme/EmotionMinuteCard", () => ({ EmotionMinuteCard: () => null }));
vi.mock("@/components/theme/SectorMap", () => ({ SectorMap: () => null }));

let loc: URL;
let replaceStateSpy: ReturnType<typeof vi.fn>;
let client: QueryClient;

function setupWindow(href: string) {
  loc = new URL(href, "http://localhost");
  replaceStateSpy = vi.fn((_state: unknown, _title: string, next: string) => {
    loc.href = new URL(next, loc).href;
  });
  vi.stubGlobal("window", {
    location: loc,
    history: { replaceState: replaceStateSpy },
    setTimeout,
    clearTimeout,
    matchMedia: () => ({ matches: false }),
  });
}

function collectElements(node: React.ReactNode, out: React.ReactElement[] = []): React.ReactElement[] {
  if (Array.isArray(node)) {
    for (const child of node) collectElements(child, out);
  } else if (React.isValidElement(node)) {
    out.push(node);
    const props = node.props as { children?: React.ReactNode };
    if (props?.children) collectElements(props.children, out);
  }
  return out;
}

function mountWorkstation() {
  const outerFiber = rt.makeFiber();
  const innerFiber = rt.makeFiber();
  const render = () => {
    rt.on = true;
    rt.client = client;
    try {
      rt.begin(outerFiber);
      const outerEl = ThemeRadarWorkstation({}) as React.ReactElement;
      rt.flush(outerFiber);
      const Inner = outerEl.type as (p: Record<string, unknown>) => React.ReactElement;
      rt.begin(innerFiber);
      const tree = Inner(outerEl.props as Record<string, unknown>);
      rt.flush(innerFiber);
      const nodes = collectElements(tree);
      const sidebar = nodes.find((n) => n.type === ThemeSectorSidebar);
      const hotStrip = nodes.find((n) => n.type === ThemeHotLiveStrip);
      const buttons = nodes.filter((n) => n.type === "button");
      return { tree, nodes, sidebar, hotStrip, buttons };
    } finally {
      rt.on = false;
    }
  };
  return {
    render,
    unmount: () => {
      rt.unmount(innerFiber);
      rt.unmount(outerFiber);
    },
  };
}

describe("O4 R2: 主题搜索防抖在切换详情与导航时不被旧 timer 踢回", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const sampleBoard = {
      trade_date: "2026-12-25",
      level: "CONCEPT",
      has_more: false,
      focus_top5: [{ sector_code: "801807k", sector_name: "商业航天", amount_yi: 80 }],
      sectors: [
        { sector_code: "801807k", sector_name: "商业航天", amount_yi: 80, pct_1d: 4.2, discovery_tracks: ["confirmed"] },
        { sector_code: "801808k", sector_name: "低空经济", amount_yi: 50, pct_1d: 2.1, discovery_tracks: ["short"] },
      ],
      discovery_counts: { all: 2, short: 1, confirmed: 1 },
    };
    client.setQueryData(["theme", "board", "CONCEPT", "resonance", "all", "", ""], {
      pages: [sampleBoard],
      pageParams: [{ offset: 0, trade_date: undefined }],
    });
    client.setQueryData(themeHotLiveQueryKey(null, "u1"), {
      data_date: "2026-12-25",
      updated_at: "2026-12-25 10:00:00",
      age_seconds: 10,
      is_stale: false,
      status: "ok",
      items: [{ theme_symbol: "801807k", theme_name: "商业航天", rank: 1, board_date: "2026-12-25" }],
    });
  });

  afterEach(() => {
    client.clear();
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("真实挂载列表输入后 85ms 点击商业航天，400ms 后仍留 detail 且未写入旧 q，返回列表不复活", () => {
    setupWindow("/theme?panel=list&level=CONCEPT");
    const app = mountWorkstation();
    const view1 = app.render();
    const sb1 = view1.sidebar!.props as {
      searchQ: string;
      onChangeSearchQ: (v: string) => void;
      onSelectSector: (code: string) => void;
    };
    expect(sb1.searchQ).toBe("");

    // User types "航天" and selects 商业航天 at 85ms (before 240ms debounce).
    sb1.onChangeSearchQ("航天");
    vi.advanceTimersByTime(85);
    sb1.onSelectSector("801807k");

    expect(loc.searchParams.get("panel")).toBe("detail");
    expect(loc.searchParams.get("pick")).toBe("801807k");
    expect(loc.searchParams.get("q")).toBeNull();

    const view2 = app.render();
    expect((view2.sidebar!.props as { searchQ: string }).searchQ).toBe("");

    // Advance well past 240ms: must stay in detail with no stale q written.
    vi.advanceTimersByTime(400);
    expect(loc.searchParams.get("panel")).toBe("detail");
    expect(loc.searchParams.get("pick")).toBe("801807k");
    expect(loc.searchParams.get("q")).toBeNull();

    // Return to the exact original list URL: cancelled timer must NOT resurrect.
    loc.href = "http://localhost/theme?panel=list&level=CONCEPT";
    app.render();
    vi.advanceTimersByTime(500);
    expect(loc.searchParams.get("q")).toBeNull();
    app.unmount();
  });

  it("工具栏切热图、切对比、同词跨页到 /review、卸载均中止旧 timer，详情侧栏新输入仍有效", () => {
    setupWindow("/theme?panel=list&level=CONCEPT");
    const app = mountWorkstation();
    const view1 = app.render();
    const sb1 = view1.sidebar!.props as { onChangeSearchQ: (v: string) => void };

    // 1. Type then click 轮动对比 before 240ms
    sb1.onChangeSearchQ("算力");
    vi.advanceTimersByTime(100);
    const compareBtn = view1.buttons.find(
      (b) => (b.props as { "aria-label"?: string })["aria-label"] === "多主线轮动对比"
    );
    expect(compareBtn).toBeTruthy();
    (compareBtn!.props as { onClick: () => void }).onClick();
    vi.advanceTimersByTime(300);
    expect(loc.searchParams.get("q")).toBeNull();

    // 2. Browser navigates to /review with same keyword before React unmount
    const view2 = app.render();
    (view2.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("军工");
    vi.advanceTimersByTime(100);
    loc.href = "http://localhost/review?day=2026-12-25";
    vi.advanceTimersByTime(300);
    expect(loc.pathname).toBe("/review");
    expect(loc.searchParams.get("q")).toBeNull();
    expect(loc.searchParams.get("panel")).toBeNull();

    // 3. Desktop detail sidebar typing still commits after 240ms (not naively blocked by panel=detail/pick)
    setupWindow("/theme?panel=detail&pick=801807k&level=CONCEPT");
    const app2 = mountWorkstation();
    const d1 = app2.render();
    (d1.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("光伏");
    vi.advanceTimersByTime(239);
    expect(loc.searchParams.get("q")).toBeNull();
    vi.advanceTimersByTime(1);
    expect(readTheme(loc.searchParams).keyword).toBe("光伏");
    expect(loc.searchParams.get("panel")).toBe("list");

    // 4. Clearing search executes immediately at 0ms; hot chip click cancels pending typing.
    const d2 = app2.render();
    (d2.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("");
    vi.advanceTimersByTime(0);
    expect(loc.searchParams.get("q")).toBeNull();

    const d3 = app2.render();
    (d3.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("芯片");
    vi.advanceTimersByTime(50);
    (d3.hotStrip!.props as { onSelectTheme: (q: string) => void }).onSelectTheme("商业航天");
    vi.advanceTimersByTime(300);
    expect(readTheme(loc.searchParams)).toMatchObject({ dimension: "CONCEPT", track: "all", keyword: "商业航天" });

    // 5. Unmount clears pending timer.
    const d4 = app2.render();
    (d4.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("机器人");
    app2.unmount();
    vi.advanceTimersByTime(300);
    expect(readTheme(loc.searchParams).keyword).toBe("商业航天");
    app.unmount();
  });

  it("useThemeSearch 暴露零 URL 副作用的 cancelPendingSearch 并恢复已提交 keyword", () => {
    setupWindow("/theme?panel=list&q=航天");
    const fiber = rt.makeFiber();
    const useRunSearch = (kw: string) => {
      rt.on = true;
      try {
        rt.begin(fiber);
        const h = useThemeSearch(kw) as ReturnType<typeof useThemeSearch> & { cancelPendingSearch?: () => void };
        rt.flush(fiber);
        return h;
      } finally {
        rt.on = false;
      }
    };
    const h1 = useRunSearch("航天");
    expect(typeof h1.cancelPendingSearch).toBe("function");
    h1.onChangeSearchQ("军工");
    const h2 = useRunSearch("航天");
    expect(h2.searchQ).toBe("军工");
    h2.cancelPendingSearch!();
    expect(replaceStateSpy).not.toHaveBeenCalled();
    const h3 = useRunSearch("航天");
    expect(h3.searchQ).toBe("航天");
    vi.advanceTimersByTime(400);
    expect(replaceStateSpy).not.toHaveBeenCalled();
    rt.unmount(fiber);
  });

  it("P1-09: 在选股器中查看慢跳转(>240ms)与展开大图隐藏侧栏均取消旧搜索，不回写旧 q", () => {
    routerPushSpy.mockClear();
    setupWindow("/theme?panel=list&level=CONCEPT");
    const app = mountWorkstation();
    try {
      const v1 = app.render();
      (v1.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("航天");
      vi.advanceTimersByTime(85);
      // Click "在选股器中查看" via ThemeConstituentsPanel prop; router.push has NOT committed yet!
      const constituents = v1.nodes.find((n) => (n.props as { onOpenInScreener?: () => void })?.onOpenInScreener);
      expect(constituents).toBeTruthy();
      (constituents!.props as { onOpenInScreener: () => void }).onOpenInScreener();
      expect(routerPushSpy).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(400);
      expect(loc.searchParams.get("q")).toBeNull();

      // Expanding detail chart hides sidebar and cancels pending search.
      const v2 = app.render();
      (v2.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ("算力");
      vi.advanceTimersByTime(85);
      const trendChart = v2.nodes.find((n) => (n.props as { onToggleExpand?: () => void })?.onToggleExpand);
      expect(trendChart).toBeTruthy();
      (trendChart!.props as { onToggleExpand: () => void }).onToggleExpand();
      vi.advanceTimersByTime(400);
      expect(loc.searchParams.get("q")).toBeNull();
    } finally {
      app.unmount();
    }
  });

  it("P1-10: 浏览器已先切换至 /review 或 detail 后调用旧渲染输入回调必须被拒，不污染新路由", () => {
    setupWindow("/theme?panel=list&level=CONCEPT");
    const app = mountWorkstation();
    try {
      const v1 = app.render();
      const staleOnChange = (v1.sidebar!.props as { onChangeSearchQ: (v: string) => void }).onChangeSearchQ;
      // 1. Browser changed to /review before component unmounted
      loc.href = "http://localhost/review?tab=hotmoney&day=2026-12-09";
      staleOnChange("航天");
      vi.advanceTimersByTime(400);
      expect(loc.pathname).toBe("/review");
      expect(loc.searchParams.get("q")).toBeNull();
      expect(loc.searchParams.get("panel")).toBeNull();

      // 2. Browser changed to detail with pick while old list handler invoked
      loc.href = "http://localhost/theme?panel=detail&pick=801807k&level=CONCEPT";
      staleOnChange("航天");
      vi.advanceTimersByTime(400);
      expect(loc.searchParams.get("panel")).toBe("detail");
      expect(loc.searchParams.get("pick")).toBe("801807k");
      expect(loc.searchParams.get("q")).toBeNull();
    } finally {
      app.unmount();
    }
  });

  it("P1-11: 带 pick 的查看全部与重置为原子清空，不被自身路由更新撤销", () => {
    for (const startUrl of [
      "/theme?panel=list&level=CONCEPT&q=abc&pick=801807k&track=short",
      "/theme?panel=detail&pick=801807k&level=CONCEPT&q=%E5%A4%8F%E9%A3%8E",
    ]) {
      setupWindow(startUrl);
      const app = mountWorkstation();
      try {
        const v1 = app.render();
        const sbProps = v1.sidebar!.props as { onReset?: () => void; onTrack: (t: string) => void; onChangeSearchQ: (v: string) => void };
        expect(typeof sbProps.onReset).toBe("function");
        sbProps.onReset!();
        // Even if router commits immediately before any 0ms timer runs:
        const v2 = app.render();
        vi.advanceTimersByTime(300);
        expect(loc.searchParams.get("q")).toBeNull();
        expect(loc.searchParams.get("pick")).toBeNull();
        expect(loc.searchParams.get("track")).toBeNull();
        expect(loc.searchParams.get("panel")).toBe("list");
        expect((v2.sidebar!.props as { searchQ: string }).searchQ).toBe("");
      } finally {
        app.unmount();
      }
    }
  });
});
