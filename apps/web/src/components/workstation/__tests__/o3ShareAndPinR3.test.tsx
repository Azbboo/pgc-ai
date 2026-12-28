import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { useCopilotPinStore } from "@/stores/copilotPinStore";
import { captureWorkspace, newTab, tabState } from "@/stores/workspaceTabs";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";
import { RightCopilotPane } from "../RightCopilotPane";
import { TradingWorkstation } from "../TradingWorkstation";

vi.mock("zustand", async (orig) => {
  const real = await orig<typeof import("zustand")>();
  type CreatorFn = import("zustand").StateCreator<unknown, [], []>;
  const wrapCreate = (initializer?: CreatorFn) => {
    const build = (fn: CreatorFn) => {
      const api = real.createStore(fn);
      const hook = (sel?: (s: unknown) => unknown) => (sel ? sel(api.getState()) : api.getState());
      return Object.assign(hook, api);
    };
    return initializer ? build(initializer) : build;
  };
  return { ...real, create: wrapCreate };
});

const streamCalls = vi.hoisted(() => [] as Array<{ symbol: string; question: string }>);
const capturedConv = vi.hoisted(() => ({
  last: null as null | { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string },
}));
const capturedIntelAsk = vi.hoisted(() => ({ fn: null as null | ((q: string) => void) }));
const capturedChartAsk = vi.hoisted(() => ({ fn: null as null | ((q: string) => void) }));

vi.mock("../copilotStream", () => ({
  streamDiagnosis: vi.fn((body: { symbol: string; question: string }) => {
    streamCalls.push(body);
    return Promise.resolve();
  }),
}));
vi.mock("@/components/advisor/useChatModels", () => ({
  useChatModels: () => ({ modelId: "auto", models: [], setModelId: () => {} }),
}));
vi.mock("@/hooks/useAuthRedirect", () => ({ useGuestAuthGate: () => vi.fn() }));
vi.mock("@/components/shared/QuickStockNotes", () => ({ QuickStockNotes: () => null }));
vi.mock("../MainlineDetail", () => ({ MainlineAssistant: () => null }));
vi.mock("../LeftWatchlistPane", () => ({ LeftWatchlistPane: () => null }));
vi.mock("../TodayPanel", () => ({ TodayPanel: () => null }));
vi.mock("../OverviewArchive", () => ({ ArchiveDays: () => null, ArchiveMembers: () => null }));
vi.mock("../CenterChartTerminal", () => ({
  CenterChartTerminal: ({ onAskAgent }: { onAskAgent: (q: string) => void }) => {
    capturedChartAsk.fn = onAskAgent;
    return null;
  },
}));
vi.mock("../StockIntelTab", () => ({
  StockIntelTab: ({ onAskIntelDiagnose }: { onAskIntelDiagnose: (q: string) => void }) => {
    capturedIntelAsk.fn = onAskIntelDiagnose;
    return null;
  },
}));
vi.mock("../CopilotConversation", () => ({
  CopilotConversation: (props: { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string }) => {
    capturedConv.last = props;
    return React.createElement("div", { "data-mock-conv": props.symbol }, props.pinTray ?? null);
  },
}));

const USER_A = { user_id: "u-r3-a", username: "a", display_name: "甲", role: "trader" as const };

function makeFundamentals(turnoverYi: number, day: string, asOf: string | null = null): StockFundamentalsResponse {
  return {
    symbol: "600519.SH", trade_date: day, as_of: asOf, is_st: false, is_suspended: false,
    suspend_reason: "", up_limit_price: null, down_limit_price: null, pe_ttm: 20, pb: 5, roe: 20,
    rev_yoy: 10, net_profit_yoy: 12, latest_forecast: null, recent_announcements: [], risk_alerts: [],
    source: "fundamental_snapshot", flow_5m: [], auction_ticks: [], chip_holders: null,
    capital_flow_5d: { days: [], main_net_5d_yi: null, margin_net_5d_yi: null, northbound_chg_5d: null, sanitized_days: 0, trade_date_latest: day },
    risk_items: [
      { key: "st_suspend", label: "ST / 停牌", status: "pass", value_text: "正常", detail_text: "正常" },
      { key: "earnings_forecast", label: "业绩预告", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "announcements_30d", label: "近 30 日排雷公告", status: "pass", value_text: "无异常", detail_text: "无异常" },
      { key: "chip_holders", label: "股东户数筹码", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "disclosure_window", label: "财报披露窗口", status: "pass", value_text: "安全", detail_text: "安全" },
    ],
    latest_turnover_yi: turnoverYi, latest_turnover_date: day,
  };
}

function findBtn(spy: { mock: { calls: unknown[][] } }, testId: string) {
  return spy.mock.calls.find(
    ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === testId
  );
}

function clickConfirm(spy: { mock: { calls: unknown[][] } }) {
  const btn = spy.mock.calls.find(
    ([tag, props, child]) => tag === "button" && child === "确认提问" && typeof (props as { onClick?: unknown })?.onClick === "function"
  );
  expect(btn, "应渲染确认提问按钮").toBeTruthy();
  (btn![1] as { onClick: () => void }).onClick();
}

const initialDesk = useTerminalStore.getState();

beforeEach(() => {
  vi.stubGlobal("React", React);
  streamCalls.length = 0;
  capturedConv.last = null;
  capturedIntelAsk.fn = null;
  capturedChartAsk.fn = null;
  useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().setAuth(USER_A, "tok-a");
  useTerminalStore.setState({
    ...initialDesk,
    activeSymbol: "600519.SH", rightTab: "copilot", lockedCopilotSymbol: null,
    watchPanel: "chart", overviewDay: null,
    pendingAgentQuestion: null, questionSymbol: null, questionContextDay: null,
    privacyMode: false, hideSymbols: false, hideResearch: false, agentMessages: [], toasts: [],
  });
});

afterEach(() => {
  useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(initialDesk);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("PGC-S64 O3 R3 · 清零 Codex R2 最后 3 项 P1", () => {
  it("P1-1: 存在历史 2026-11-27 待确认态时，主图点击「AI 诊股」覆盖必须重置为 live 并仅发实时桶 Pin（0 旧 11-27 Pin）", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useCopilotPinStore.getState().pinItem({ id: "p-live", symbol: "600519.SH", kind: "risk", label: "实时Pin", factText: "实时当日盘面事实" });
    useCopilotPinStore.getState().pinItem({ id: "p-hist", symbol: "600519.SH", kind: "risk", asOfDay: "2026-11-27", label: "历史11-27", factText: "旧历史11-27陈旧事实" });

    // Seed pending historical 2026-11-27 question first
    useTerminalStore.getState().openFullWatch("600519.SH", {
      rightTab: "copilot",
      question: "旧历史2026-11-27问题",
      asOfDay: "2026-11-27",
    });
    expect(useTerminalStore.getState().questionContextDay).toBe("2026-11-27");

    // Mount TradingWorkstation and click main chart "AI 诊股" (onAskAgent) to overwrite pending question
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <TradingWorkstation />
      </QueryClientProvider>
    );
    expect(capturedChartAsk.fn).toBeTruthy();
    capturedChartAsk.fn!("请诊断当前实时走势");
    expect(useTerminalStore.getState().questionContextDay).toBeNull();

    // Confirm the newly overwritten live question via TradingWorkstation -> RightCopilotPane
    const spy = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <TradingWorkstation />
      </QueryClientProvider>
    );
    clickConfirm(spy);
    spy.mockRestore();

    expect(streamCalls).toHaveLength(1);
    expect(streamCalls[0].question).toContain("实时当日盘面事实");
    expect(streamCalls[0].question).not.toContain("旧历史11-27陈旧事实");
  });

  it("P1-2: 历史 4亿 与今日 5亿 产生完全相同排雷文本，切页签后今日确认仅带实时 Pin（0 旧 11-27 Pin 串台）", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", "2026-11-27", USER_A.user_id), makeFundamentals(4.0, "2026-11-27", "2026-11-27"));
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), makeFundamentals(5.0, "2026-12-28", null));

    useCopilotPinStore.getState().pinItem({ id: "p-live", symbol: "600519.SH", kind: "risk", label: "今日实时Pin", factText: "今日12-28实时事实" });
    useCopilotPinStore.getState().pinItem({ id: "p-hist", symbol: "600519.SH", kind: "risk", asOfDay: "2026-11-27", label: "历史11-27Pin", factText: "历史11-27陈旧事实" });

    // 1. Trigger historical 4亿 deep check (produces exact same 0-danger/0-warn prompt text as today's 5亿!)
    let histPrompt = "";
    const spyH = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" asOfDay="2026-11-27" onAskDeepCheck={(q) => { histPrompt = q; }} />
      </QueryClientProvider>
    );
    (findBtn(spyH, "risk-checklist-ask-ai")![1] as { onClick: () => void }).onClick();
    spyH.mockRestore();

    // 2. Switch workspace tab (resets scalar questionContextDay)
    const next = newTab(captureWorkspace(useTerminalStore.getState()), 1);
    useTerminalStore.setState(tabState(next));
    expect(useTerminalStore.getState().questionContextDay).toBeNull();

    // 3. Today's 5亿 risk card produces identical prompt text; open as live pending question & confirm
    let livePrompt = "";
    const spyL = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" onAskDeepCheck={(q) => { livePrompt = q; }} />
      </QueryClientProvider>
    );
    (findBtn(spyL, "risk-checklist-ask-ai")![1] as { onClick: () => void }).onClick();
    spyL.mockRestore();
    expect(livePrompt).toBe(histPrompt);

    const spyConfirm = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={livePrompt} target="600519.SH" externalQuestionDay={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    clickConfirm(spyConfirm);
    spyConfirm.mockRestore();

    expect(streamCalls).toHaveLength(1);
    expect(streamCalls[0].question).toContain("今日12-28实时事实");
    expect(streamCalls[0].question).not.toContain("历史11-27陈旧事实");
  });

  it("P1-3: 历史托盘可见时手打表单仅发历史桶 Pin，清空历史托盘后手打发 0 Pin（绝不夹带不可见实时 0.50亿 高危），且情报直发仍发实时 Pin", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useCopilotPinStore.getState().pinItem({ id: "p-live", symbol: "600519.SH", kind: "risk", label: "实时高危", factText: "实时0.50亿1高危事实" });
    useCopilotPinStore.getState().pinItem({ id: "p-hist", symbol: "600519.SH", kind: "risk", asOfDay: "2026-11-27", label: "历史11-27", factText: "历史2026-11-27事实" });

    // 1. Historical 2026-11-27 tray is visible -> manual form submit carries ONLY 2026-11-27 pin (0 live pin)
    const spyTray = vi.spyOn(React, "createElement");
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion="历史待确认问题" target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(html).toContain('data-pin-context-day="2026-11-27"');
    expect(capturedConv.last!.onAsk("历史托盘可见时手打追问")).toBe(true);
    expect(streamCalls).toHaveLength(1);
    expect(streamCalls[0].question).toContain("历史2026-11-27事实");
    expect(streamCalls[0].question).not.toContain("实时0.50亿1高危事实");

    // 2. Click Clear on visible historical tray -> manual form submit MUST send 0 pins (never hidden live pin!)
    (findBtn(spyTray, "copilot-pin-clear")![1] as { onClick: () => void }).onClick();
    spyTray.mockRestore();
    expect(useCopilotPinStore.getState().getPins("600519.SH", "2026-11-27")).toHaveLength(0);
    expect(useCopilotPinStore.getState().getPins("600519.SH", "live")).toHaveLength(1);

    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion="历史待确认问题" target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedConv.last!.onAsk("清空历史托盘后手打追问")).toBe(true);
    expect(streamCalls).toHaveLength(2);
    expect(streamCalls[1].question).toBe("清空历史托盘后手打追问");
    expect(streamCalls[1].question).not.toContain("实时0.50亿1高危事实");

    // 3. Explicit Intel tab live direct send still accurately attaches live bucket pin!
    useTerminalStore.setState({ rightTab: "intel" });
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion="历史待确认问题" target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedIntelAsk.fn).toBeTruthy();
    capturedIntelAsk.fn!("情报页显式实时排雷");
    expect(streamCalls).toHaveLength(3);
    expect(streamCalls[2].question).toContain("实时0.50亿1高危事实");
  });
});
