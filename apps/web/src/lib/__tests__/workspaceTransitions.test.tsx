import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider, QueryObserver, type QueryObserverOptions } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DeductionWorkspace } from "@/components/deduction/DeductionWorkspace";
import { EchelonWorkspace } from "@/components/echelon/EchelonWorkspace";
import { StockScreenerWorkspace } from "@/components/screener/StockScreenerWorkspace";
import { useTradeJournal } from "@/components/trade/useTradeJournal";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { RollingDayPulse } from "@/types/terminal";

let client: QueryClient;
let observer: QueryObserver | undefined;
let watch: string;
let params: URLSearchParams;

// Reuse the mounted observer across static renders. Only the transport is held pending.
// All keys, enabled flags and placeholder policies come from the real workspace hooks.
vi.mock("@tanstack/react-query", async (load) => {
  const real = await load<typeof import("@tanstack/react-query")>();
  return {
    ...real,
    useQuery(options: QueryObserverOptions) {
      if (options.queryKey[0] !== watch) return real.useQuery(options);
      const next = { ...options, queryFn: () => new Promise<never>(() => {}) };
      if (!observer) {
        observer = new real.QueryObserver(client, next);
        observer.subscribe(() => {});
      } else observer.setOptions(next);
      return observer.getCurrentResult();
    },
  };
});
vi.mock("next/navigation", () => ({
  usePathname: () => "/" + watch,
  useSearchParams: () => params,
  useRouter: () => ({}),
}));
vi.mock("@/components/deduction/ReviewOverviewFlow", () => ({
  ReviewOverviewFlow: ({ tradeDate }: { tradeDate: string }) => <span>复盘数据 {tradeDate}</span>,
}));
vi.mock("@/components/screener/StrategyNavSidebar", () => ({ StrategyNavSidebar: () => null }));
vi.mock("@/components/screener/StrategyBriefBar", () => ({
  StrategyBriefBar: ({ arena }: { arena: { trade_date: string } }) => <span>雷达数据 {arena.trade_date}</span>,
}));
vi.mock("@/components/screener/CandidateScopeBar", () => ({
  CandidateScopeBar: () => null, NoQualifiedCandidates: () => null,
}));

const day = "2026-12-11";
const prior = "2026-12-10";

function render(view: React.ReactElement) {
  return renderToStaticMarkup(<QueryClientProvider client={client}>{view}</QueryClientProvider>);
}

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  client = new QueryClient();
  params = new URLSearchParams();
  useTerminalStore.setState({
    ...useTerminalStore.getInitialState(), dayIdx: 1, rollingDays: [{ iso: prior }, { iso: day }] as RollingDayPulse[],
  });
});
afterEach(() => {
  observer?.destroy();
  observer = undefined;
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("跨查询切换", () => {
  it.each(["echelon", "review", "screener"])("%s 暂存原内容，更新中显示细条且暂停旧操作", (view) => {
    watch = view;
    let page: React.ReactElement;
    let label: string;
    if (view === "echelon") {
      useTerminalStore.setState({ echelonMode: "TODAY" });
      client.setQueryData(["echelon", "board-ladder", day], {
        trade_date: day, ladder_tiers: [{ tier_label: "梯队原记录", stocks: [] }],
        sankey: { nodes: [], links: [] }, treemap: { children: [] },
      });
      page = <EchelonWorkspace />;
      label = "梯队原记录";
    } else if (view === "review") {
      client.setQueryData(["review", "cycle", day], {
        trade_date: day, emotion_header: { pulse_metrics: {} }, dragon_tiger: { summary_stats: {} },
      });
      page = <DeductionWorkspace />;
      label = "复盘数据 " + day;
    } else {
      params.set("mode", "radar");
      client.setQueryData(["screener", "arena", "opportunities", "", "", "", ""], {
        trade_date: day, strategies: [], items: [], emotion: {},
        selected_strategy: { strategy_id: "opportunities", best_stages: [] },
      });
      page = <StockScreenerWorkspace />;
      label = "雷达数据 " + day;
    }
    const first = render(page);
    expect(first).toContain(label);
    expect(first).not.toContain("data-fetching-bar");
    useTerminalStore.setState({ dayIdx: 0 });
    params.set("scene", "first_board");
    const next = render(page);
    expect(observer?.getCurrentResult().isPlaceholderData).toBe(true);
    expect(next).toContain(label);
    expect(next).toContain("data-fetching-bar");
    expect(next).toContain("inert=");
    expect(next).not.toMatch(/data-workspace-skeleton|正在汇总大盘情绪|正在读取当日候选/);
  });

  it("账本仅在同一用户可见时平滑过渡，私密模式和换人立即清空", () => {
    watch = "trade-journal";
    client.setQueryData(["trade-journal", "one", "actual", "main"], { revision: 13 });
    function Book({ userId = "one", book = "main", hidden = false }) {
      const { data } = useTradeJournal({ userId, book, hidden, token: "test", account: "actual" });
      return <span>{data?.revision}</span>;
    }
    expect(render(<Book />)).toContain("13");
    expect(render(<Book book="other" />)).toContain("13");
    expect(render(<Book hidden />)).not.toContain("13");
    expect(render(<Book userId="two" />)).not.toContain("13");
  });
});
