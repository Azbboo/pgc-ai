import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { stockEnrichmentQueryKey, themeHotLiveQueryKey } from "@/lib/liveEnrichmentApi";
import { readTheme } from "@/components/theme/discoveryRoute";
import { buildTradingMinuteSeries, parseTradingMinuteSlot } from "@/components/theme/emotionMinuteChart";
import { ThemeHotLiveStrip } from "@/components/theme/ThemeHotLiveStrip";
import { ThemeRadarWorkstation } from "@/components/theme/ThemeRadarWorkstation";
import { StockHoldersQaCard } from "@/components/workstation/StockHoldersQaCard";

// Reproduce the first commit after navigation. The input still holds the previous
// value while the router already exposes the new keyword. SSR normally skips effects.
const navigation = vi.hoisted(() => ({
  pending: false,
  effects: [] as Array<() => void | (() => void)>,
}));
vi.mock("react", async (load) => {
  const react = await load<typeof import("react")>();
  return {
    ...react,
    useState: (initial: unknown) =>
      react.useState(navigation.pending && initial === "商业航天" ? "" : initial),
    useEffect: (effect: () => void | (() => void), deps?: unknown[]) => {
      if (navigation.pending && deps?.includes("商业航天")) navigation.effects.push(effect);
      react.useEffect(effect, deps);
    },
  };
});
vi.mock("next/navigation", () => ({
  useRouter: () => ({}),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("@/stores/useTerminalStore", () => ({
  useTerminalStore: (select: (state: object) => unknown) => select({ places: {} }),
  useAuthStore: (select: (state: object) => unknown) => select({ authUser: { user_id: "reader" } }),
}));
vi.mock("@/components/theme/useSectorActions", () => ({ useSectorActions: () => ({}) }));
vi.mock("@/components/theme/ThemeSectorSidebar", () => ({ ThemeSectorSidebar: () => null }));
vi.mock("@/components/theme/StyleDrawer", () => ({ StyleDrawer: () => null }));
vi.mock("@/components/theme/SectorDossier", () => ({ SectorDossier: () => null }));
vi.mock("@/components/theme/DiscoveryDay", () => ({ DiscoveryDay: () => null }));
vi.mock("@/components/theme/SubthemeCrossMarketView", () => ({ SubthemeToggle: () => null }));

const today = "2026-11-16";
const key = themeHotLiveQueryKey(null, "reader");
function board(day: string | null, age = 60) {
  return {
    data_date: day, updated_at: "2026-11-16 09:59:00", age_seconds: age, is_stale: false, status: "ok",
    items: [{
      theme_symbol: "801807k", theme_name: "商业航天", rank: 1, board_date: day,
      lead_stock_symbol: "600118.SH", lead_stock_name: "领涨甲",
    }],
  };
}

let client: QueryClient;
function render(child: React.ReactElement = <ThemeHotLiveStrip onSelectTheme={vi.fn()} onOpenStock={vi.fn()} />) {
  return renderToStaticMarkup(<QueryClientProvider client={client}>{child}</QueryClientProvider>);
}

describe("O4 R2 visibility and interactions", () => {
  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-11-16T10:00:00+08:00"));
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  });
  afterEach(() => {
    navigation.pending = false;
    navigation.effects.length = 0;
    client.clear();
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("never dates an unanswered question by the future reply or event", () => {
    client.setQueryData(stockEnrichmentQueryKey("600519.SH", "2026-11-13", "reader"), {
      symbol: "600519.SH", interactive_qa: { status: "ok", items: [{
        qa_id: "1", question: "提问", question_time: "2026-11-12 09:00:00", answer: "",
        published_at: "2026-11-16 09:30:00", answer_time: "2026-11-16 09:30:00",
      }] },
    });
    const html = render(<StockHoldersQaCard symbol="600519.SH" asOfDay="2026-11-13" initialTab="qa" />);
    expect(html).toContain("仅已公开提问");
    expect(html).toContain("11-12");
    expect(html).not.toContain("11-16");
  });

  it("preserves both midday endpoints with distinct coordinates and rejects non-zero seconds", () => {
    const points = [{ time: "11:30:00", score: 30 }, { time: "13:00:00", score: 45 }];
    const chart = buildTradingMinuteSeries(points, (p) => p.score, 0, 100, 241, 100, 0, 0);
    expect(chart.paths).toEqual(["M120.0,70.0 L121.0,55.0"]);
    expect(parseTradingMinuteSlot("09:31:01")).toBeNull();
    expect(parseTradingMinuteSlot("15:00:00")).toBe(241);
  });

  it("distinguishes board and collection days and disables stale leaders", () => {
    client.setQueryData(key, board("2026-11-13"));
    const html = render();
    expect(html).toContain("11-13");
    expect(html).toContain("采集");
    expect(html).toContain("11-16 09:59");
    expect(html).toContain("已延迟");
    expect(html).not.toContain("查看领涨股");
    client.setQueryData(key, board(null));
    expect(render()).toContain("榜单日未知");
  });

  it("ages from last success across 32.5 minutes of rejected refreshes", async () => {
    client.setQueryData(key, board(today));
    expect(render()).toContain("查看领涨股");
    const fetcher = vi.fn().mockRejectedValue(new Error("offline"));
    for (let i = 0; i < 21; i++) {
      vi.advanceTimersByTime(90_000);
      await expect(client.fetchQuery({ queryKey: key, queryFn: fetcher })).rejects.toThrow("offline");
    }
    vi.advanceTimersByTime(60_000);
    expect(client.getQueryState(key)?.status).toBe("error");
    expect(fetcher).toHaveBeenCalledTimes(21);
    expect(render()).toContain("已延迟");
    expect(render()).not.toContain("查看领涨股");
  });

  it("adds elapsed seconds to source age and observes Shanghai midnight", () => {
    client.setQueryData(key, board(today, 1799));
    vi.advanceTimersByTime(1000);
    expect(render()).toContain("查看领涨股");
    vi.advanceTimersByTime(1000);
    expect(render()).toContain("已延迟");
    vi.setSystemTime(new Date("2026-11-16T16:01:00Z"));
    client.setQueryData(key, board(today, 0));
    expect(render()).toContain("已延迟");
  });

  it("clicks the hot chip from industry and clears the previous selection and track", () => {
    const location = new URL("http://local/theme?panel=list&level=INDUSTRY&track=short&pick=old&name=old&q=old");
    const replaceState = vi.fn((_state, _title, path) => { location.href = new URL(path, location).href; });
    vi.stubGlobal("window", { location, history: { replaceState } });
    client.setQueryData(key, board(today));
    // Capture the actual button handler during server rendering in Vitest's node environment.
    const elements = vi.spyOn(React, "createElement");
    expect(render(<ThemeRadarWorkstation />)).toContain("商业航天");
    const chip = elements.mock.results.find(({ value }) =>
      value?.type === "button" && value.props.className?.includes("hover:text-optic") &&
      React.Children.toArray(value.props.children).some((child) =>
        React.isValidElement<{ children?: string }>(child) && child.props.children === "商业航天"
      )
    );
    expect(chip).toBeDefined();
    chip!.value.props.onClick();
    expect(replaceState).toHaveBeenCalledOnce();
    expect(readTheme(location.searchParams)).toMatchObject({
      dimension: "CONCEPT", track: "all", selectedCode: "", keyword: "商业航天", showMap: false,
    });
  });

  it("does not write the old blank input back after navigation and cancels pending typing on a chip click", () => {
    const location = new URL("http://local/theme?level=CONCEPT&panel=list&q=商业航天");
    const replaceState = vi.fn((_state, _title, path) => { location.href = new URL(path, location).href; });
    vi.stubGlobal("window", { location, history: { replaceState }, setTimeout, clearTimeout });
    client.setQueryData(key, board(today));
    const elements = vi.spyOn(React, "createElement");
    navigation.pending = true;
    render(<ThemeRadarWorkstation />);
    expect(navigation.effects.length).toBeGreaterThan(0);
    const cleanups = navigation.effects.map((effect) => effect());
    vi.advanceTimersByTime(300);
    expect(replaceState).not.toHaveBeenCalled();
    expect(readTheme(location.searchParams).keyword).toBe("商业航天");

    const sidebar = elements.mock.results.find(({ value }) => value?.props?.onChangeSearchQ);
    const strip = elements.mock.results.find(({ value }) => value?.type === ThemeHotLiveStrip);
    const search = sidebar!.value.props.onChangeSearchQ;
    search("光伏");
    vi.advanceTimersByTime(100);
    strip!.value.props.onSelectTheme("商业航天");
    vi.advanceTimersByTime(300);
    expect(replaceState).not.toHaveBeenCalled();

    search("军工");
    search("  航空  ");
    vi.advanceTimersByTime(239);
    expect(replaceState).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(readTheme(location.searchParams).keyword).toBe("航空");
    expect(replaceState).toHaveBeenCalledOnce();
    cleanups.forEach((cleanup) => cleanup?.());
  });
});
