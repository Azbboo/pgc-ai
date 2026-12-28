import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useMarketDate } from "@/hooks/useMarketDate";
import { useSheetField } from "@/hooks/useSheetField";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { FlightDeckBar } from "@/components/layout/FlightDeckBar";
import type { RollingDayPulse, WorkstationView } from "@/types/core";

(globalThis as unknown as { React: typeof React }).React = React;

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  const patched = { ...actual, useSyncExternalStore: (_sub: unknown, read: () => unknown) => read() };
  return { ...patched, default: patched };
});

vi.mock("zustand", async () => {
  const actual = await vi.importActual<typeof import("zustand")>("zustand");
  type Bound = ((sel?: (s: unknown) => unknown) => unknown) & { getState: () => unknown };
  const wrap = (store: Bound) =>
    Object.assign((sel?: (s: unknown) => unknown) => (sel ? sel(store.getState()) : store.getState()), store);
  return {
    ...actual,
    create: (init?: unknown) =>
      init ? wrap(actual.create(init as never) as unknown as Bound) : (fn: unknown) => wrap(actual.create(fn as never) as unknown as Bound),
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => window.location.pathname,
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

const DAYS = [
  { iso: "2026-12-24", stage: "分歧", up: 2100, down: 2800, zt: 45, dt: 12, turnover_yi: 12000, sh_pct: -0.4 },
  { iso: "2026-12-25", stage: "修复", up: 3500, down: 1400, zt: 78, dt: 3, turnover_yi: 14500, sh_pct: 1.1 },
] as unknown as RollingDayPulse[];

let loc: URL;
let replaceStateSpy: ReturnType<typeof vi.fn>;

function setUrl(href: string) {
  loc = new URL(href, "http://localhost");
  replaceStateSpy = vi.fn((_state: unknown, _title: string, next: string) => {
    const resolved = new URL(next, loc);
    loc.href = resolved.href;
  });
  vi.stubGlobal("window", {
    location: loc,
    history: { replaceState: replaceStateSpy },
    matchMedia: () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
}

function runHook(view: WorkstationView, search: string, savedTab?: string) {
  let result!: ReturnType<typeof useMarketDate>;
  function Harness() {
    const [, setSavedTab] = useSheetField<string>("review/active", "overview");
    if (savedTab !== undefined) setSavedTab(savedTab);
    result = useMarketDate(view, search);
    return null;
  }
  renderToStaticMarkup(<Harness />);
  return result;
}

describe("PGC-B27: 顶栏返回今日完整退出历史龙虎榜", () => {
  beforeEach(() => {
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
    useTerminalStore.setState({
      ...useTerminalStore.getInitialState(),
      rollingDays: DAYS,
      dayIdx: 0,
      activeView: "review",
    });
  });

  afterEach(() => {
    useTerminalStore.setState(useTerminalStore.getInitialState());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("在两个顶栏入口触发同一 endReview，一次性清空龙虎榜深链参数并保留 tab/sub/无关参数/hash", () => {
    setUrl(
      "/review?tab=hotmoney&sub=daily&day=2026-12-24&date=2026-12-24&observed=2026-12-24&cutoff=1&reviewAt=2026-12-24&symbol=600410.SH&camp=INST&flag=resonance&keep=1#seat-top"
    );
    const date = runHook("review", loc.search.slice(1));
    expect(date.day).toBe("2026-12-24");

    // Verify both TopWorkstationBar and FlightDeckBar wire the exact same endReview callback.
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const createSpy = vi.spyOn(React, "createElement");
    renderToStaticMarkup(<QueryClientProvider client={qc}><TopWorkstationBar date={date} /></QueryClientProvider>);
    const topBtn = createSpy.mock.calls.find(
      ([tag, props]) => tag === "button" && (props as { "aria-label"?: string })?.["aria-label"] === "结束回看并返回最新交易日"
    );
    expect(topBtn).toBeTruthy();
    (topBtn![1] as { onClick: () => void }).onClick();

    expect(replaceStateSpy).toHaveBeenCalledTimes(1);
    expect(loc.pathname).toBe("/review");
    expect(loc.hash).toBe("#seat-top");
    for (const k of ["day", "date", "observed", "cutoff", "reviewAt", "symbol", "camp", "flag"]) {
      expect(loc.searchParams.has(k), k).toBe(false);
    }
    expect(loc.searchParams.get("tab")).toBe("hotmoney");
    expect(loc.searchParams.get("sub")).toBe("daily");
    expect(loc.searchParams.get("keep")).toBe("1");
    expect(useTerminalStore.getState().dayIdx).toBe(1);

    // Repeat via FlightDeckBar button on a fresh deep link.
    useTerminalStore.setState({ dayIdx: 0 });
    setUrl("/review?tab=hotmoney&sub=lhb&day=2026-12-24&symbol=002439.SZ&camp=HOT_HIGH&flag=three_day_add#hash2");
    const date2 = runHook("review", loc.search.slice(1));
    createSpy.mockClear();
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <FlightDeckBar
          controls={{ current: { activeView: "review" }, search: loc.search } as never}
          date={date2}
          onOpenQuickFill={vi.fn()}
        />
      </QueryClientProvider>
    );
    const flightBtn = createSpy.mock.calls.find(
      ([tag, props]) => tag === "button" && (props as { "aria-label"?: string })?.["aria-label"] === "返回今日"
    );
    expect(flightBtn).toBeTruthy();
    (flightBtn![1] as { onClick: () => void }).onClick();
    expect(replaceStateSpy).toHaveBeenCalledTimes(1);
    expect(loc.searchParams.get("symbol")).toBeNull();
    expect(loc.searchParams.get("camp")).toBeNull();
    expect(loc.searchParams.get("flag")).toBeNull();
    expect(loc.searchParams.get("tab")).toBe("hotmoney");
    expect(loc.searchParams.get("sub")).toBe("lhb");
    expect(loc.hash).toBe("#hash2");
    expect(useTerminalStore.getState().dayIdx).toBe(1);
  });

  it("覆盖缺省 sub、已保存 hotmoney tab、显式最新日、空 day 以及无 day 旧日历带 cutoff=1", () => {
    // 1. Saved tab = hotmoney, missing tab & sub in URL
    setUrl("/review?day=2026-12-24&symbol=600410.SH&camp=INST&flag=resonance");
    runHook("review", loc.search.slice(1), "hotmoney").endReview();
    expect(loc.search).toBe("");
    expect(useTerminalStore.getState().dayIdx).toBe(1);

    // 2. Explicit latest day (same-day exit)
    useTerminalStore.setState({ dayIdx: 1 });
    setUrl("/review?tab=hotmoney&day=2026-12-25&symbol=600410.SH&camp=NORTH");
    runHook("review", loc.search.slice(1)).endReview();
    expect(loc.searchParams.get("day")).toBeNull();
    expect(loc.searchParams.get("symbol")).toBeNull();
    expect(loc.searchParams.get("camp")).toBeNull();
    expect(loc.searchParams.get("tab")).toBe("hotmoney");

    // 3. Empty day=
    useTerminalStore.setState({ dayIdx: 0 });
    setUrl("/review?tab=hotmoney&day=&symbol=600410.SH&flag=resonance");
    runHook("review", loc.search.slice(1)).endReview();
    expect(loc.searchParams.has("day")).toBe(false);
    expect(loc.searchParams.has("symbol")).toBe(false);
    expect(loc.searchParams.has("flag")).toBe(false);
    expect(useTerminalStore.getState().dayIdx).toBe(1);

    // 4. Calendar source (no day param, dayIdx=0, cutoff=1 + symbol/camp/flag)
    useTerminalStore.setState({ dayIdx: 0 });
    setUrl("/review?tab=hotmoney&sub=daily&cutoff=1&symbol=600410.SH&camp=INST&flag=resonance#cal");
    const cal = runHook("review", loc.search.slice(1));
    expect(cal.day).toBe("2026-12-24");
    cal.endReview();
    expect(replaceStateSpy).toHaveBeenCalledTimes(1);
    expect(loc.searchParams.get("cutoff")).toBeNull();
    expect(loc.searchParams.get("symbol")).toBeNull();
    expect(loc.searchParams.get("camp")).toBeNull();
    expect(loc.searchParams.get("flag")).toBeNull();
    expect(loc.searchParams.get("tab")).toBe("hotmoney");
    expect(loc.hash).toBe("#cal");
    expect(useTerminalStore.getState().dayIdx).toBe(1);
  });

  it("过期回调在通用处理前直接退出，不破坏已跳转的新路由或跨日新深链", () => {
    setUrl("/review?tab=hotmoney&sub=daily&day=2026-12-24&symbol=600410.SH&camp=INST");
    const stale = runHook("review", loc.search.slice(1));

    // Browser navigated to a new cross-day deep link before stale callback fires.
    setUrl("/review?tab=hotmoney&sub=daily&day=2026-12-25&symbol=002439.SZ&camp=NORTH");
    useTerminalStore.setState({ dayIdx: 0 });
    stale.endReview();
    expect(replaceStateSpy).not.toHaveBeenCalled();
    expect(loc.searchParams.get("day")).toBe("2026-12-25");
    expect(loc.searchParams.get("symbol")).toBe("002439.SZ");
    expect(useTerminalStore.getState().dayIdx).toBe(0);

    // Browser navigated to another workspace (/theme).
    setUrl("/theme?day=2026-12-24&pick=801807k&q=航天");
    stale.endReview();
    expect(replaceStateSpy).not.toHaveBeenCalled();
    expect(loc.pathname).toBe("/theme");
    expect(loc.searchParams.get("day")).toBe("2026-12-24");
  });

  it("保护 tab=deduction、holdings/seats、overview/signals 及其他工作台的 symbol 参数", () => {
    // Explicit deduction tab even when savedTab is hotmoney!
    setUrl("/review?tab=deduction&day=2026-12-24&symbol=600410.SH&camp=INST");
    runHook("review", loc.search.slice(1), "hotmoney").endReview();
    expect(loc.searchParams.get("day")).toBeNull();
    expect(loc.searchParams.get("symbol")).toBe("600410.SH");
    expect(loc.searchParams.get("camp")).toBe("INST");

    // Non-daily hotmoney sub-tabs: holdings & seats
    for (const sub of ["holdings", "seats"]) {
      useTerminalStore.setState({ dayIdx: 0 });
      setUrl(`/review?tab=hotmoney&sub=${sub}&day=2026-12-24&symbol=600410.SH`);
      runHook("review", loc.search.slice(1)).endReview();
      expect(loc.searchParams.get("day")).toBeNull();
      expect(loc.searchParams.get("symbol")).toBe("600410.SH");
    }

    // Other review primary tabs & other workspaces keep original behavior.
    setUrl("/review?tab=overview&day=2026-12-24&symbol=600410.SH");
    runHook("review", loc.search.slice(1)).endReview();
    expect(loc.searchParams.get("symbol")).toBe("600410.SH");

    setUrl("/screener?day=2026-12-24&symbol=600410.SH&camp=INST");
    runHook("screener", loc.search.slice(1)).endReview();
    expect(loc.searchParams.get("day")).toBeNull();
    expect(loc.searchParams.get("symbol")).toBe("600410.SH");
    expect(loc.searchParams.get("camp")).toBe("INST");

    setUrl("/theme?day=2026-12-24&symbol=600410.SH&q=航天");
    runHook("theme", loc.search.slice(1)).endReview();
    expect(loc.searchParams.get("day")).toBeNull();
    expect(loc.searchParams.get("symbol")).toBe("600410.SH");
    expect(loc.searchParams.get("q")).toBe("航天");
  });
});
