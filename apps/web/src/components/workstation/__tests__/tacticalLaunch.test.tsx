import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { WarRoomProposalCard } from "@/components/agent/WarRoomProposalCard";
import { AuctionCandidateCards } from "@/components/screener/AuctionCandidateCards";
import { AuctionStockDetailPanel } from "@/components/screener/AuctionStockDetailPanel";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AgentProposalItem } from "@/types/tradingAgent";
import type { AuctionCandidateItem } from "@/types/callAuction";
import { CopilotConversation } from "../CopilotConversation";
import { AuctionTacticalLaunch, TacticalLaunch, ThemeTacticalLaunch } from "../TacticalLaunch";

vi.mock("@/hooks/useNarrowScreen", () => ({ useSmallWorkspace: () => false }));
vi.mock("@/hooks/useStudy", () => ({ useStudy: () => vi.fn() }));
vi.mock("../RelatedStudies", () => ({ RelatedStudies: () => null }));

const symbol = "600410.SH";
const levels = { low: 23.1, high: 23.6, stop: 22, target: 26 };
const candidate = {
  symbol, m_price: 20, cur_price: 21, name: "测试", code: "600410", hunter_score: 82,
  veto_reasons: [], strategy_labels: [], seal_state: "none", brief: {}, sector_score: 18,
} as unknown as AuctionCandidateItem;
const state = useTerminalStore.getState;
let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  client = new QueryClient();
});
afterEach(() => {
  client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("战术推演只由显式操作启动", () => {
  it("竞价优先撮合价，缺失时使用日内价格，主线无效价和隐私模式不显示按钮", () => {
    expect(AuctionTacticalLaunch({ item: candidate })?.props.levels.high).toBe(20);
    expect(AuctionTacticalLaunch({ item: { ...candidate, m_price: 0 } })?.props.levels.high).toBe(21);
    expect(AuctionTacticalLaunch({ item: { ...candidate, m_price: NaN, cur_price: 0 } })).toBeNull();
    expect(ThemeTacticalLaunch({ symbol, price: Infinity })).toBeNull();
    const launch = () => renderToStaticMarkup(<ThemeTacticalLaunch symbol={symbol} price={23.48} />);
    expect(launch()).toContain("带入现价展开K线战术推演");
    useTerminalStore.setState({ hideResearch: true });
    expect(launch()).toBe("");
    expect(state().tacticalSeed).toBeNull();
  });
  it("竞价行和详情在回放中同时收起推演入口", () => {
    const render = (historical: boolean) => renderToStaticMarkup(
      <>
        <AuctionCandidateCards
          strategyFilter="all" strategyCounts={{}} selectedSectorName={null} tradeDate="2026-12-11"
          plans={null} pool={null} isHistoricalReplay={historical} preview={false} candidates={[candidate]}
          onChangeStrategyFilter={vi.fn()} onClearSector={vi.fn()} onSelectStock={vi.fn()} onAddToPool={vi.fn()}
        />
        <AuctionStockDetailPanel item={candidate} history={null} trace={null} loading={false} historical={historical} />
      </>,
    );
    expect(render(false).match(/aria-label="战术推演"/g)).toHaveLength(2);
    expect(render(true)).toContain("当日回放");
    expect(render(true)).not.toContain("战术推演");
    expect(state().tacticalSeed).toBeNull();
  });
  it.each(["参谋点位", "提案点位", "副驾驶点位", "竞价推演", "主线推演"] as const)(
    "%s 阻止行事件，仅带入草稿，副驾驶不跳页", (sourceLabel) => {
      useTerminalStore.setState({ activeView: "theme" });
      let click!: (e: { stopPropagation: () => void }) => void;
      function Probe() {
        const button = TacticalLaunch({ sourceLabel, symbol, levels });
        click = button?.props.onClick;
        return button;
      }
      renderToStaticMarkup(<Probe />);
      expect(state().tacticalSeed).toBeNull();
      const stopPropagation = vi.fn();
      click({ stopPropagation });
      expect(stopPropagation).toHaveBeenCalledOnce();
      expect(state()).toMatchObject({
        activeView: sourceLabel === "副驾驶点位" ? "theme" : "watch",
        chartPlan: "draft", klineAdjustMode: "none", tacticalSeed: { symbol, sourceLabel, ...levels },
      });
    },
  );
  it.each(["RISK_BOOK_PLAN", "RESEARCH_POOL_ADD"])("%s 仅合法股票与四个原始价位齐全时展示", (type) => {
    const proposal: AgentProposalItem = {
      proposal_id: "first", run_id: "r", brief_id: "", user_id: "member", title: "核对", rationale: "",
      target_ref_id: "", expires_at: null, resolved_at: null, created_at: null,
      symbol, proposal_type: type, name: "样本", status: "PENDING", risk_check: {},
      payload: { strike_low: 23.1, strike_high: 23.6, stop_price: 22, target_price: 26 },
    };
    const onResolve = vi.fn();
    const html = (change: Partial<AgentProposalItem>) => renderToStaticMarkup(
      <WarRoomProposalCard proposal={{ ...proposal, ...change }} onResolve={onResolve} />,
    );
    expect(html({})).toContain("观察 23.10–23.60 · 防守 22.00 · 目标 26.00");
    expect(html({ symbol: "bad" })).not.toContain("落入战术带");
    expect(html({ payload: { ...proposal.payload, symbol: "000001.SZ" } })).not.toContain("落入战术带");
    expect(html({ payload: { ...proposal.payload, stop_price: 24 } })).not.toContain("落入战术带");
    expect(onResolve).not.toHaveBeenCalled();
  });
  it("副驾驶只识别同股完整回答，复用图表参考价剔除指数", () => {
    const msg = { id: "a", symbol, ts: "09:25", agent: "副驾驶", content: "低吸位23.48，止损22，目标26" };
    client.setQueryData(chartQuoteKey(null, symbol, "day", "1y", "qfq"), { quote: { price: 23.48 } });
    const html = (pending = false) => renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <CopilotConversation name="样本" symbol={symbol} active locked={false} onToggleLock={vi.fn()}
          onAsk={vi.fn()} onReview={vi.fn()} onStop={vi.fn()} pending={pending ? "diagnose" : null} sourceLabel={() => "研判"} />
      </QueryClientProvider>,
    );
    useTerminalStore.setState({ agentMessages: [{ ...msg, role: "assistant" }] });
    expect(html()).toMatch(/<dt>入场.*23.48.*<dt>防守.*22.00.*<dt>目标.*26.00.*落入战术带/);
    expect(html(true)).not.toContain("落入战术带");
    expect(html(true)).toContain("正在读取 样本 量价、均线与主线结构…");
    useTerminalStore.setState({ agentMessages: [{ ...msg, role: "assistant", engineMode: "大模型研判" }] });
    expect(html()).toMatch(/research\?symbol=600410.SH.*存入研究档案/);
    useTerminalStore.setState({ hideResearch: true });
    expect(html()).not.toMatch(/落入战术带|存入研究档案|<dt>入场/);
    useTerminalStore.setState({ hideResearch: false });
    useTerminalStore.setState({ agentMessages: [{ ...msg, role: "user" }] });
    expect(html()).not.toContain("落入战术带");
    useTerminalStore.setState({ agentMessages: [{ ...msg, role: "assistant", content: "低吸位3632，止损3500，目标3800" }] });
    expect(html()).not.toContain("落入战术带");
  });
});
