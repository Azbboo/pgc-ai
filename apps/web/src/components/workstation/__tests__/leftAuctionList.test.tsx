import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { callAuctionApi } from "@/lib/callAuctionApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AuctionCandidateItem, AuctionMatrixPayload } from "@/types/callAuction";
import { CallAuctionWorkspace } from "@/components/screener/CallAuctionWorkspace";
import { shanghaiDay } from "@/components/screener/auctionPlan";
import { getAuctionRows, LeftAuctionList } from "../LeftAuctionList";
import { auctionAction } from "../AuctionRowDetails";
import { auctionQuote, type QuoteOrder } from "../watchlistOrder";
import { AuctionSectorBoard } from "@/components/screener/AuctionSectorBoard";
import { AuctionWindVaneStrip } from "@/components/screener/AuctionWindVaneStrip";
import { AuctionAiBadge } from "@/components/screener/AuctionAiBadge";
import type { AuctionSectorBoardItem, AuctionWarningItem } from "@/types/callAuction";
import { buildAnchorTactical } from "../tacticalModel";

const up: AuctionCandidateItem = {
  name: "样本甲", code: "600410", symbol: "600410.SH", strategy_tags: ["auction_hunter"],
  strategy_labels: ["竞价猎手抢筹"], hunter_score: 82, hunter_grade: "A", sector_name: "机器人",
  sector_score: 16, peer_rank: 2, seal_state: "none", chg_risk_flag: false, gate_passed: true,
  veto_reasons: [], dual_ai_prob: 72, dual_ai_raw: 70, pro_score: 78, k3_risk: 6,
  dual_veto: false, verdict_tier: "A_PICK", engine_mode: "量化规则视图", m_price: 10.32, auc_pct_chg: 3.2,
  auc_amt_yi: 1.24, auc_vol_ratio: 2.1, auc_to_pre_vol_pct: 3.2, auc_net_wan: 540, quote_status: "LIVE",
  cur_price: 10.51, cur_pct_chg: 5.1, after_auc_pct: 1.84, brief: {}, tail_pattern: "TAIL_SURGE",
};
const down = { ...up, symbol: "600411.SH", code: "600411", name: "样本乙", dual_ai_prob: 88,
  tail_pattern: "MILD_FADE", cur_price: 10, cur_pct_chg: 0, after_auc_pct: -3.1 };
const matrix: AuctionMatrixPayload = {
  trade_date: shanghaiDay(), phase: "FROZEN_0925", is_frozen: true, phase_label: "09:25 已定格",
  scorer_version: "v6", is_historical_replay: false, display_state: "frozen",
  ai_status: "pending", ai_status_label: "量化秒出 · AI 评分中", engine_mode: "量化规则视图", emotion: {},
  sector_board: [], nuclear_warnings: [], overheat_warnings: [], locked_limit_bellwethers: [],
  strategy_counts: { all: 2 }, candidates: [up, down], calibration_summary: {},
};

const initial = vi.hoisted(() => new Map<unknown, string>());
vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof React>();
  return { ...react, useState: (value: unknown) => react.useState(initial.get(value) ?? value) };
});

vi.mock("next/navigation", () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/components/screener/useAuctionPlan", () => ({
  useAuctionPlan: () => ({ plans: new Set([down.symbol]), book: null, pool: null }),
}));
vi.mock("@/components/screener/useAuctionMatrix", () => ({
  useAuctionMatrix: () => ({ matrix, availableDates: [], loading: false }),
}));
vi.mock("@/components/deduction/AuctionJudgePanel", () => ({ AuctionScenarioDialog: () => null }));

let client: QueryClient;

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, getSnapshot) => getSnapshot());
  client = new QueryClient();
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), leftTab: "auction", activeView: "watch" });
});
afterEach(() => {
  initial.clear();
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  useTerminalStore.setState(useTerminalStore.getInitialState());
});

async function renderList(data = matrix, order: QuoteOrder = null) {
  vi.spyOn(callAuctionApi, "getAuctionMatrix").mockResolvedValue(data);
  client.setQueryData(["market", "auction-list", "matrix", "selected"], await getAuctionRows("matrix", "selected"));
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <LeftAuctionList mode="matrix" broken="selected" setMode={vi.fn()} setBroken={vi.fn()}
        order={order} onOrder={vi.fn()} onSelect={vi.fn()} />
    </QueryClientProvider>
  );
}

describe("左栏竞价精选", () => {
  it("缺少名称的历史响应使用代码作为左栏名称和提示", async () => {
    const html = await renderList({ ...matrix, candidates: [{ ...up, name: "   " }] });
    expect(html).toContain('data-stock-name="600410"');
    expect(html).toContain('title="600410 ');
    expect(html).not.toContain("undefined");
  });

  it("显示现价、强弱、尾段、计划筛选及独立推演按钮", async () => {
    const html = await renderList();
    for (const label of ["现价", "涨跌幅", "10.51", "+5.10%", "竞后 +1.84%", "竞后 -3.10%", "竞 +3.20%",
      "尾段抢筹", "尾段回落", "量化秒出 · AI 评分中", "全部", "计划内", "开盘走强", "推演"]) {
      expect(html).toContain(label);
    }
    expect(html).toMatch(/开盘走强<span[^>]*>1</);
    expect(html).toMatch(/计划内<span[^>]*>1</);
    expect(html).toMatch(/<\/button><span[^>]*><button[^>]*aria-label="落入战术带"/);
    expect(html).not.toMatch(/<button\b(?:(?!<\/button>)[\s\S])*<button\b/);
    expect(html).toMatch(/bg-up\/15 text-up[^>]*>竞后 \+1.84%/);
    expect(html).toMatch(/bg-down\/15 text-down[^>]*>竞后 -3.10%/);
  });

  it("开盘前及缺少涨跌幅时保留撮合口径", async () => {
    const pre = { ...up, quote_status: "PRE_OPEN", after_auc_pct: null };
    const html = await renderList({ ...matrix, candidates: [pre] });
    expect(html).toContain("撮合价");
    expect(html).toContain("竞价涨幅");
    expect(html).toContain("10.32");
    expect(html).not.toContain("10.51");
    expect(html).toMatch(/开盘走强<span[^>]*>0</);
    expect(auctionQuote({ ...up, cur_pct_chg: null })).toEqual({ price: 10.32, change: 3.2, live: false });
    expect(auctionQuote({ ...up, quote_status: "CLOSED" }).live).toBe(true);
  });

  it.each(["privacyMode", "hideSymbols", "hideResearch"] as const)("尊重 %s", async (key) => {
    useTerminalStore.setState({ [key]: true });
    expect(await renderList()).not.toContain("落入战术带");
  });

  it("以撮合价为锚原地拉起可编辑草稿，缺撮合价才采用现价", () => {
    const seed = vi.spyOn(useTerminalStore.getState(), "openTacticalSeed");
    for (const row of [up, { ...up, m_price: 0 }]) {
      const button = auctionAction(row);
      const stopPropagation = vi.fn();
      button?.props.onClick({ stopPropagation });
      expect(stopPropagation).toHaveBeenCalledOnce();
      expect(seed).toHaveBeenLastCalledWith({
        symbol: up.symbol, sourceLabel: "竞价推演", navigate: false, ...buildAnchorTactical(row.m_price || 10.51),
      });
      expect(useTerminalStore.getState()).toMatchObject({ activeSymbol: up.symbol, chartPlan: "draft", activeView: "watch" });
    }
    expect(auctionAction({ ...up, m_price: 0, cur_price: null })).toBeNull();
  });

  it.each(["single", "dual"] as const)("%s 布局下原地推演保留竞价页签并切换主图", (chartLayoutMode) => {
    useTerminalStore.setState({ chartLayoutMode, leftTab: "auction", activeSymbol: down.symbol, mobileWatchPane: "list" });
    auctionAction(up)?.props.onClick({ stopPropagation: vi.fn() });
    expect(useTerminalStore.getState()).toMatchObject({
      leftTab: "auction", activeView: "watch", activeSymbol: up.symbol, chartLayoutMode: "single",
      mobileWatchPane: "chart", chartPlan: "draft",
      tacticalSeed: { symbol: up.symbol, sourceLabel: "竞价推演", ...buildAnchorTactical(up.m_price) },
    });
  });

  it("矩阵页同步显示评分阶段与表头对应的强弱排序", () => {
    const html = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CallAuctionWorkspace selectedDate="" setSelectedDate={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
      </QueryClientProvider>
    );
    expect(html).toContain("量化秒出 · AI 评分中");
    expect(html).toMatch(/aria-pressed="true"[^>]*>综合分</);
    expect(html).toMatch(/aria-pressed="false"[^>]*>相对竞价强弱</);
    expect(html).toContain('aria-sort="descending"');
  });

  it("同日旧 V5 与缺版本批次严格只读且清零旧标签", async () => {
    for (const legacy of [
      { ...matrix, scorer_version: "v5" as const },
      { ...matrix, scorer_version: undefined },
    ]) {
      const html = await renderList(legacy);
      expect(html).toContain("历史旧口径只读归档");
      expect(html).not.toContain("AI 评分中");
      expect(html).not.toContain("落入战术带");
      expect(html).not.toContain("竞价猎手");
    }
    const v6Html = await renderList(matrix);
    expect(v6Html).toContain("稳健");
    expect(v6Html).not.toContain("竞价猎手");
  });
});

function selectable(html: string) {
  expect(html).not.toMatch(/<div[^>]*data-stock-symbol/);
  expect(html).not.toMatch(/<button\b(?:(?!<\/button>)[\s\S])*<button\b/);
  return Array.from(html.matchAll(/<button[^>]*data-stock-symbol="([^"]+)"[^>]*data-stock-name="([^"]+)"/g),
    ([, symbol, name]) => [symbol, name]);
}

it("主按钮按筛选排序提供键盘翻股与滑动切股序列", async () => {
  const order = { metric: "change" as const, ascending: true };
  expect(selectable(await renderList(matrix, order))).toEqual([[down.symbol, down.name], [up.symbol, up.name]]);
  for (const [key, row] of [["rising", up], ["planned", down]] as const) {
    initial.set("all", key);
    expect(selectable(await renderList(matrix, order))).toEqual([[row.symbol, row.name]]);
  }
});

it.each([true, false])("现价与缺价混合时缺价留空且排在末尾，明细为 %s", async (details) => {
  useTerminalStore.setState({ quoteColumns: { auction: { details } } });
  const missing = { ...down, m_price: 9.95, auc_pct_chg: 3.21, cur_price: null, cur_pct_chg: null, after_auc_pct: null };
  for (const ascending of [true, false]) {
    const html = await renderList({ ...matrix, candidates: [missing, up] }, { metric: "price", ascending });
    expect(selectable(html)).toEqual([[up.symbol, up.name], [missing.symbol, missing.name]]);
    expect(html).toContain("撮合价 9.95");
    const text = html.replace(/<[^>]*>/g, " ");
    expect(text).toContain("现价");
    expect(text).toContain("10.51");
    expect(text).not.toMatch(/9\.95|3\.21%/);
    expect(text.match(/—/g)).toHaveLength(2);
  }
});

it("对比总览原地推演沿用当前竞价模式和排序，跨页仍进入单图", () => {
  const state = useTerminalStore.getState;
  state().setListControls({ mode: "all_strong", orders: { auction: { metric: "price", ascending: true } } });
  state().selectWatchScene("dual");
  state().selectWatchScene("overview");
  state().setLeftTab("auction");
  state().setListControls({ mode: "matrix", broken: "all", orders: { auction: { metric: "change", ascending: false } } });
  const current = state().listControls;
  expect(state()).toMatchObject({ leftTab: "auction", chartLayoutMode: "dual", watchPanel: "overview" });
  auctionAction(up)?.props.onClick({ stopPropagation: vi.fn() });
  expect(state().listControls).toBe(current);
  expect(state()).toMatchObject({ leftTab: "auction", chartLayoutMode: "single", watchPanel: "chart",
    chartPlan: "draft", activeSymbol: up.symbol, mobileWatchPane: "chart" });
  useTerminalStore.setState({ activeView: "screener", leftTab: "auction" });
  state().openTacticalSeed({ symbol: down.symbol, sourceLabel: "竞价推演", ...buildAnchorTactical(down.m_price)! });
  expect(state()).toMatchObject({ activeView: "watch", previousView: "screener", activeSymbol: down.symbol });
  expect(state().leftTab).not.toBe("auction");
});

it("未定格和空态不出现已定格徽章", () => {
  expect(renderToStaticMarkup(<AuctionAiBadge />)).toBe("");
  expect(renderToStaticMarkup(<AuctionAiBadge status="recomputed" />)).toContain("实时量化复算 · 未定格");
});

it("板块量比与两类风向标金额缺失时展示待核", () => {
  const sector = { theme_code: "T", theme_name: "样本", avg_chg: 1, stock_count: 5, strong_cnt: 2,
    sector_score: 15, auc_net: 0 } as AuctionSectorBoardItem;
  const board = renderToStaticMarkup(<AuctionSectorBoard sectors={[sector]} selectedSector={null}
    allCandidateCount={2} onSelectSector={vi.fn()} />);
  expect(board).toContain("待核");
  for (const tab of ["nuclear", "overheat"]) {
    initial.set(null, tab);
    const warning = { symbol: up.symbol, name: up.name, auc_pct_chg: 1 } as AuctionWarningItem;
    const html = renderToStaticMarkup(<AuctionWindVaneStrip bellwethers={[]} nuclearWarnings={[warning]}
      overheatWarnings={[{ ...warning, auc_amt_yi: Infinity }]} onSelectStock={vi.fn()} />);
    expect(html).toContain("待核");
    expect(html).not.toMatch(/NaN|undefined|Infinity/);
  }
});
