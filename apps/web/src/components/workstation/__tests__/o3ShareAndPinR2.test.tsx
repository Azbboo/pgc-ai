import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useCopilotPinStore } from "@/stores/copilotPinStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KlineMarkerItem, KlineMarkersPayload, UniversalKlineResponse } from "@/types/terminal";
import { PreviewChart, previewDefaults } from "@/components/modals/PreviewChart";
import { StockShareExportPopover } from "../StockShareExportPopover";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";
import { CopilotPinTray } from "../CopilotPinTray";
import { RightCopilotPane } from "../RightCopilotPane";
import { KlineMarkerCard } from "../KlineMarkerCard";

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

type StreamCallback = (text: string, engine?: string, state?: Record<string, unknown>) => void;
const streamControl = vi.hoisted(() => ({
  calls: [] as Array<{ symbol: string; question: string }>,
  mode: "resolve" as "resolve" | "manual",
  emit: null as null | StreamCallback,
  resolve: null as null | (() => void),
  reject: null as null | ((err: unknown) => void),
  signal: null as null | AbortSignal,
}));

vi.mock("../copilotStream", () => ({
  streamDiagnosis: vi.fn(
    (body: { symbol: string; question: string }, _token: string, signal: AbortSignal, cb: StreamCallback) => {
      streamControl.calls.push(body);
      streamControl.signal = signal;
      streamControl.emit = cb;
      if (streamControl.mode === "resolve") return Promise.resolve();
      return new Promise<void>((res, rej) => {
        streamControl.resolve = res;
        streamControl.reject = rej;
      });
    }
  ),
}));

const capturedConv = vi.hoisted(() => ({
  last: null as null | { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string },
}));
const capturedIntelAsk = vi.hoisted(() => ({ fn: null as null | ((q: string) => void) }));

vi.mock("@/components/advisor/useChatModels", () => ({
  useChatModels: () => ({ modelId: "auto", models: [], setModelId: () => {} }),
}));
vi.mock("@/hooks/useAuthRedirect", () => ({ useGuestAuthGate: () => vi.fn() }));
vi.mock("@/components/shared/QuickStockNotes", () => ({ QuickStockNotes: () => null }));
vi.mock("../MainlineDetail", () => ({ MainlineAssistant: () => null }));
vi.mock("../ProKlineChart", () => ({ ProKlineChart: () => null }));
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

const USER_A = { user_id: "u-r2-a", username: "a", display_name: "甲", role: "trader" as const };
const USER_B = { user_id: "u-r2-b", username: "b", display_name: "乙", role: "trader" as const };

function makeFundamentals(overrides: Partial<StockFundamentalsResponse> = {}): StockFundamentalsResponse {
  return {
    symbol: "600519.SH", trade_date: "2026-12-28", as_of: null, is_st: false, is_suspended: false,
    suspend_reason: "", up_limit_price: null, down_limit_price: null, pe_ttm: 20, pb: 5, roe: 20,
    rev_yoy: 10, net_profit_yoy: 12, latest_forecast: null, recent_announcements: [], risk_alerts: [],
    source: "fundamental_snapshot", flow_5m: [], auction_ticks: [], chip_holders: null,
    capital_flow_5d: { days: [], main_net_5d_yi: null, margin_net_5d_yi: null, northbound_chg_5d: null, sanitized_days: 0, trade_date_latest: "2026-12-28" },
    risk_items: [
      { key: "st_suspend", label: "ST / 停牌", status: "pass", value_text: "正常", detail_text: "正常" },
      { key: "earnings_forecast", label: "业绩预告", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "announcements_30d", label: "近 30 日排雷公告", status: "pass", value_text: "无异常", detail_text: "无异常" },
      { key: "chip_holders", label: "股东户数筹码", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "unknown", value_text: "暂无", detail_text: "暂无" },
      { key: "disclosure_window", label: "财报披露窗口", status: "pass", value_text: "安全", detail_text: "安全" },
    ],
    latest_turnover_yi: 4.0, latest_turnover_date: "2026-12-25",
    ...overrides,
  };
}

function findBtn(spy: { mock: { calls: unknown[][] } }, testId: string) {
  return spy.mock.calls.find(
    ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === testId
  );
}

function createCanvasHarness(deferToBlob = false) {
  const drawnTexts: string[] = [];
  const createdUrls: string[] = [];
  const clickedDownloads: string[] = [];
  let pendingBlobCb: ((blob: Blob | null) => void) | null = null;
  const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x01]);
  const fakeCtx = {
    scale: vi.fn(), fillRect: vi.fn(),
    fillText: vi.fn((text: string) => drawnTexts.push(String(text))),
    measureText: vi.fn((text: string) => ({ width: String(text).length * 9 })),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    beginPath: vi.fn(), roundRect: vi.fn(), rect: vi.fn(), arc: vi.fn(),
    fill: vi.fn(), stroke: vi.fn(), save: vi.fn(), restore: vi.fn(), clip: vi.fn(), drawImage: vi.fn(),
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textAlign: "left",
  };
  const fakeCanvas = {
    width: 0, height: 0, isConnected: false,
    getContext: vi.fn(() => fakeCtx),
    toBlob: vi.fn((cb: (blob: Blob | null) => void) => {
      if (deferToBlob) pendingBlobCb = cb;
      else cb(new Blob([pngBytes], { type: "image/png" }));
    }),
  };
  vi.stubGlobal("document", {
    createElement: vi.fn((tag: string) => {
      if (tag === "canvas") return fakeCanvas;
      const link = { href: "", download: "", style: { display: "" }, click: vi.fn(() => clickedDownloads.push(link.download)) };
      return link;
    }),
    body: { appendChild: vi.fn(), removeChild: vi.fn() },
    addEventListener: vi.fn(), removeEventListener: vi.fn(),
  });
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  URL.createObjectURL = vi.fn(() => { const u = `blob:r2-${createdUrls.length + 1}`; createdUrls.push(u); return u; });
  URL.revokeObjectURL = vi.fn();
  return {
    drawnTexts, createdUrls, clickedDownloads,
    resolveDeferredBlob: () => pendingBlobCb?.(new Blob([pngBytes], { type: "image/png" })),
    restoreUrl: () => { URL.createObjectURL = origCreate; URL.revokeObjectURL = origRevoke; },
  };
}

const initialDesk = useTerminalStore.getState();

beforeEach(() => {
  vi.stubGlobal("React", React);
  streamControl.calls.length = 0;
  streamControl.mode = "resolve";
  streamControl.emit = null;
  streamControl.resolve = null;
  streamControl.reject = null;
  streamControl.signal = null;
  capturedConv.last = null;
  capturedIntelAsk.fn = null;
  useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().setAuth(USER_A, "tok-a");
  useTerminalStore.setState({
    ...initialDesk,
    activeSymbol: "600519.SH", rightTab: "copilot", lockedCopilotSymbol: null,
    klinePeriod: "day", klineRange: "1y", klineAdjustMode: "qfq",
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

describe("PGC-S64 O3 R2 · 根治 Codex R1 全部 6 项 P1", () => {
  it("P1-1: toBlob 期间隐私 false->true->false、账号 A->B->A、标的 A->B->A 往返均首次变更即永久取消（0 createObjectURL / 0 下载）", async () => {
    const env = createCanvasHarness(true);
    try {
      const scenarios: Array<() => void> = [
        // 1. Privacy ABA round-trip
        () => {
          useTerminalStore.setState({ privacyMode: true });
          useTerminalStore.setState({ privacyMode: false });
        },
        // 2. Account ABA round-trip
        () => {
          useAuthStore.getState().setAuth(USER_B, "tok-b");
          useAuthStore.getState().setAuth(USER_A, "tok-a");
        },
        // 3. Symbol ABA round-trip
        () => {
          useTerminalStore.setState({ activeSymbol: "300750.SZ" });
          useTerminalStore.setState({ activeSymbol: "600519.SH" });
        },
      ];
      for (const runAba of scenarios) {
        const spy = vi.spyOn(React, "createElement");
        renderToStaticMarkup(<StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={2} />);
        const pending = (findBtn(spy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
        spy.mockRestore();
        runAba();
        env.resolveDeferredBlob();
        await pending;
      }
      expect(env.createdUrls).toHaveLength(0);
      expect(env.clickedDownloads).toHaveLength(0);
    } finally {
      env.restoreUrl();
    }
  });

  it("P1-2: 挂起历史 2026-11-27 待确认问题后先发实时排雷，再返回确认历史问题时两路 contextDay 彻底隔离", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), makeFundamentals({ latest_turnover_yi: 0.5, latest_turnover_date: "2026-12-28" }));
    qc.setQueryData(fundamentalsQueryKey("600519.SH", "2026-11-27", USER_A.user_id), makeFundamentals({ as_of: "2026-11-27", trade_date: "2026-11-27", latest_turnover_yi: 4.0, latest_turnover_date: "2026-11-27" }));

    // Pin live 0.50亿 (1高危) + historical 2026-11-27 4.0亿 (0高危)
    useCopilotPinStore.getState().pinItem({ id: "pretrade-8:live", symbol: "600519.SH", kind: "risk", label: "风控 · 1高危", factText: "8项风控(1高危)，日内流动性:0.50亿" });
    useCopilotPinStore.getState().pinItem({ id: "pretrade-8:2026-11-27", symbol: "600519.SH", kind: "risk", asOfDay: "2026-11-27", label: "2026-11-27 风控 · 0高危", factText: "2026-11-27 8项风控(0高危)，日内流动性:4.00亿" });

    // 1. Trigger historical 2026-11-27 deep-check -> openFullWatch stores question + asOfDay atomically
    let histPrompt = "";
    const spyHist = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" asOfDay="2026-11-27" onAskDeepCheck={(q) => { histPrompt = q; }} />
      </QueryClientProvider>
    );
    (findBtn(spyHist, "risk-checklist-ask-ai")![1] as { onClick: () => void }).onClick();
    spyHist.mockRestore();

    // 2. While historical question is still pending, user triggers live StockRiskChecklistCard deep-check from Intel tab!
    useTerminalStore.setState({ rightTab: "intel" });
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={histPrompt} target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedIntelAsk.fn).toBeTruthy();
    const spyLiveCard = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard
          symbol="600519.SH"
          stockName="贵州茅台"
          onAskDeepCheck={(q) => capturedIntelAsk.fn!(q)}
        />
      </QueryClientProvider>
    );
    (findBtn(spyLiveCard, "risk-checklist-ask-ai")![1] as { onClick: () => void }).onClick();
    spyLiveCard.mockRestore();
    expect(streamControl.calls).toHaveLength(1);
    expect(streamControl.calls[0].question).toContain("0.50亿");
    expect(streamControl.calls[0].question).not.toContain("4.00亿");

    // 3. Return to Copilot tab and confirm pending historical 2026-11-27 question -> MUST use 2026-11-27 bucket ONLY!
    useTerminalStore.setState({ rightTab: "copilot" });
    const spyPane = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={histPrompt} target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    const confirmBtn = spyPane.mock.calls.find(([t, p, c]) => t === "button" && c === "确认提问" && typeof (p as { onClick?: unknown })?.onClick === "function");
    expect(confirmBtn).toBeTruthy();
    (confirmBtn![1] as { onClick: () => void }).onClick();
    spyPane.mockRestore();

    expect(streamControl.calls).toHaveLength(2);
    expect(streamControl.calls[1].question).toContain("4.00亿");
    expect(streamControl.calls[1].question).not.toContain("0.50亿");
    expect(streamControl.calls[1].question).not.toContain("1高危");
  });

  it("P1-3: 历史待确认态下 CopilotPinTray 展示并仅清空 2026-11-27 桶，保留实时 Pin，确认发送零历史 Pin 泄露", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useCopilotPinStore.getState().pinItem({ id: "live-p", symbol: "600519.SH", kind: "risk", label: "实时高危", factText: "实时0.50亿高危" });
    useCopilotPinStore.getState().pinItem({ id: "hist-p", symbol: "600519.SH", kind: "risk", asOfDay: "2026-11-27", label: "历史2026-11-27", factText: "历史2026-11-27事实" });

    // Register historical question context via externalQuestionDay (passed from TradingWorkstation)
    const histQ = "请复盘2026-11-27盘面风险";
    const spyTray = vi.spyOn(React, "createElement");
    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={histQ} target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    // Tray must display 2026-11-27 bucket, NOT live bucket!
    expect(html).toContain('data-pin-context-day="2026-11-27"');
    expect(html).toContain("历史2026-11-27");
    expect(html).not.toContain("实时高危");

    // Click Clear on tray -> clears ONLY 2026-11-27 bucket, live pin remains intact!
    (findBtn(spyTray, "copilot-pin-clear")![1] as { onClick: () => void }).onClick();
    spyTray.mockRestore();
    expect(useCopilotPinStore.getState().getPins("600519.SH", "2026-11-27")).toHaveLength(0);
    expect(useCopilotPinStore.getState().getPins("600519.SH", "live")).toHaveLength(1);
    expect(renderToStaticMarkup(<CopilotPinTray symbol="600519.SH" />)).toContain("实时高危");

    // Confirm historical question -> sends 0 pins (neither cleared historical nor live)!
    const spyConfirm = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={histQ} target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    const confirmBtn = spyConfirm.mock.calls.find(([t, p, c]) => t === "button" && c === "确认提问" && typeof (p as { onClick?: unknown })?.onClick === "function");
    (confirmBtn![1] as { onClick: () => void }).onClick();
    spyConfirm.mockRestore();
    expect(streamControl.calls).toHaveLength(1);
    expect(streamControl.calls[0].question).toBe(histQ);
  });

  it("P1-4: PreviewChart(asOfDay=2026-11-27) 透传 asOfDay 至 KlineMarkerCard，钉选/取消严格落在历史桶零污染 live 桶", () => {
    const marker: KlineMarkerItem = {
      date: "2026-11-26", kind: "lhb_buy", short_label: "龙虎买", title: "游资净买", detail: "净买1.2亿",
      close: 1500, pct_chg: 9.9, top_seat: "章盟主", auth_label: "高可信", auth_grade: "HIGH", net_wan: 12000,
      seats: [{ side: "BUY", trader_name: "章盟主", seat_name: "国泰君安上海江苏路", role_type: "一线游资", buy_wan: 12000, sell_wan: 0, net_wan: 12000, auth_grade: "HIGH", auth_label: "高可信", auth_reason: "高可信" }],
    };
    const payload: KlineMarkersPayload = {
      symbol: "600519.SH", name: "贵州茅台", board_limit_pct: 10, bar_count: 20,
      summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "龙虎买" },
      markers: [marker],
    };

    // Verify PreviewChart forwards asOfDay prop to KlineMarkerCard
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["preview-events", "600519.SH", "1y", "2026-11-27"], payload);
    const previewData = {
      symbol: "600519.SH", code: "600519", name: "贵州茅台", industry: "白酒", period: "day",
      latest_trade_date: "2026-11-27", data_origin: "offline", is_closed_final: true, adj_applied: false,
      quote: { price: 1500, prevClose: 1480, open: 1485, high: 1510, low: 1475, pctChg: 1.35, turnoverYi: 12, turnoverKnown: true, volMult: 1, ma5: 1490, ma10: 1480 },
      bars: [
        { iso: "2026-11-26", o: 1450, h: 1500, l: 1440, c: 1500, prev: 1400, pctChg: 7.1, turnoverYi: 12, turnoverKnown: true, hasTrades: true, vMult: 1, ma5: 1480, ma10: 1460, ma20: 1450, ma60: 1400, bollU: 1520, bollL: 1420, dif: 0, dea: 0, macd: 0 },
        { iso: "2026-11-27", o: 1485, h: 1510, l: 1475, c: 1500, prev: 1500, pctChg: 0, turnoverYi: 10, turnoverKnown: true, hasTrades: true, vMult: 1, ma5: 1490, ma10: 1470, ma20: 1455, ma60: 1405, bollU: 1525, bollL: 1425, dif: 0, dea: 0, macd: 0 },
      ],
      intraday_bars: [], chip_bins: [],
    } as unknown as UniversalKlineResponse;
    const spyPrev = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <PreviewChart
          symbol="600519.SH" asOfDay="2026-11-27" period="day" range="1y"
          setPeriod={() => {}} setRange={() => {}} defaults={{ ...previewDefaults(), events: true }}
          data={previewData} busy={false} failed={false} reload={{ current: () => {} }}
        />
      </QueryClientProvider>
    );
    const kmcCall = spyPrev.mock.calls.find(([comp]) => comp === KlineMarkerCard);
    expect(kmcCall).toBeTruthy();
    expect((kmcCall![1] as Record<string, unknown>).asOfDay).toBe("2026-11-27");
    spyPrev.mockRestore();

    // Pin via KlineMarkerCard(asOfDay="2026-11-27") -> ONLY in 2026-11-27 bucket, live stays empty
    const spyPin = vi.spyOn(React, "createElement");
    renderToStaticMarkup(<KlineMarkerCard inline asOfDay="2026-11-27" payload={payload} selectedMarker={marker} onSelectMarker={() => {}} />);
    (findBtn(spyPin, "kline-marker-pin-btn")![1] as { onClick: () => void }).onClick();
    spyPin.mockRestore();
    expect(useCopilotPinStore.getState().getPins("600519.SH", "2026-11-27")).toHaveLength(1);
    expect(useCopilotPinStore.getState().getPins("600519.SH", "live")).toHaveLength(0);

    // Unpin via KlineMarkerCard(asOfDay="2026-11-27") -> removes cleanly from 2026-11-27 bucket
    const spyUnpin = vi.spyOn(React, "createElement");
    const htmlPinned = renderToStaticMarkup(<KlineMarkerCard inline asOfDay="2026-11-27" payload={payload} selectedMarker={marker} onSelectMarker={() => {}} />);
    expect(htmlPinned).toMatch(/data-testid="kline-marker-pin-btn"[^>]*aria-pressed="true"/);
    (findBtn(spyUnpin, "kline-marker-pin-btn")![1] as { onClick: () => void }).onClick();
    spyUnpin.mockRestore();
    expect(useCopilotPinStore.getState().getPins("600519.SH", "2026-11-27")).toHaveLength(0);
  });

  it("P1-5: 周/月K下仍参与日线缓存(12-28 0.50亿)+分时+后端(12-25 4亿)三路比较，三端一致判高危且禁止周聚合20亿兜底", async () => {
    const env = createCanvasHarness();
    const writeText = vi.fn(async (_t: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), makeFundamentals({ latest_turnover_yi: 4.0, latest_turnover_date: "2026-12-25" }));
      qc.setQueryData(chartQuoteKey(USER_A.user_id, "600519.SH", "day", "1y", "qfq"), {
        symbol: "600519.SH", period: "day", latest_trade_date: "2026-12-28",
        quote: { turnoverYi: 0.5, turnoverKnown: true }, bars: [],
      } as unknown as UniversalKlineResponse);

      for (const period of ["week", "month"] as const) {
        env.drawnTexts.length = 0;
        writeText.mockClear();
        useTerminalStore.setState({ klinePeriod: period });

        // Risk card sees 12-28 0.50亿 danger
        const cardHtml = renderToStaticMarkup(
          <QueryClientProvider client={qc}>
            <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" onAskDeepCheck={() => {}} />
          </QueryClientProvider>
        );
        expect(cardHtml).toContain('data-risk-key="intraday_liquidity" data-risk-status="danger"');

        // Share popover (Markdown + PNG) MUST ALSO see 12-28 0.50亿 danger despite week/month 20亿 aggregated turnover!
        const spy = vi.spyOn(React, "createElement");
        renderToStaticMarkup(
          <QueryClientProvider client={qc}>
            <StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={1} turnoverYi={20.0} period={period} />
          </QueryClientProvider>
        );
        await (findBtn(spy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
        await (findBtn(spy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
        spy.mockRestore();

        const md = String(writeText.mock.calls[0]?.[0] ?? "");
        expect(md).toContain("[高危] **日内流动性**：0.50亿");
        expect(env.drawnTexts.some((t) => t.includes("0.50亿"))).toBe(true);
        expect(env.drawnTexts.some((t) => t.includes("1 项高危"))).toBe(true);
      }
    } finally {
      env.restoreUrl();
    }
  });

  it("P1-6: SSE 收到「正在深度推演」及半句 delta 未 DONE 时 PNG/Markdown 均拒收半句；DONE 后导出完整结论；中途 abort 后仍诚实空态", async () => {
    const env = createCanvasHarness();
    const writeText = vi.fn(async (_t: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      streamControl.mode = "manual";

      renderToStaticMarkup(
        <QueryClientProvider client={qc}>
          <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
        </QueryClientProvider>
      );
      expect(capturedConv.last!.onAsk("分析量价结构")).toBe(true);

      // Step 1: Streaming status + partial delta (NO DONE yet!)
      streamControl.emit!("", undefined, { statusLabel: "正在深度推演" });
      streamControl.emit!("该股量能放大，但");

      const exportAndCheck = async () => {
        env.drawnTexts.length = 0;
        writeText.mockClear();
        const spy = vi.spyOn(React, "createElement");
        renderToStaticMarkup(<StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={1} />);
        await (findBtn(spy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
        await (findBtn(spy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
        spy.mockRestore();
        return { md: String(writeText.mock.calls[0]?.[0] ?? ""), texts: [...env.drawnTexts] };
      };

      const mid = await exportAndCheck();
      expect(mid.md).toContain("尚未生成 AI 诊断");
      expect(mid.md).not.toContain("该股量能放大，但");
      expect(mid.texts.some((t) => t.includes("尚未生成 AI 诊断"))).toBe(true);
      expect(mid.texts.some((t) => t.includes("该股量能放大，但"))).toBe(false);

      // Step 2: Stream receives final delta and [DONE] resolves -> BOTH Markdown & PNG export full conclusion!
      streamControl.emit!("该股量能放大，但需留意前高压力。", "live");
      streamControl.resolve!();
      await Promise.resolve();
      await Promise.resolve();

      const done = await exportAndCheck();
      expect(done.md).toContain("该股量能放大，但需留意前高压力。");
      expect(done.texts.some((t) => t.includes("该股量能放大，但需留意前高压力。"))).toBe(true);

      // Step 3: Start a new stream and abort mid-flight -> must NOT export partial/stopped text!
      useTerminalStore.setState({ agentMessages: [] });
      renderToStaticMarkup(
        <QueryClientProvider client={qc}>
          <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
        </QueryClientProvider>
      );
      expect(capturedConv.last!.onAsk("再次诊断")).toBe(true);
      streamControl.emit!("半截回答内容");
      // Simulate abort via error/abort
      streamControl.reject!(new Error("aborted"));
      await Promise.resolve();
      await Promise.resolve();

      const aborted = await exportAndCheck();
      expect(aborted.md).toContain("尚未生成 AI 诊断");
      expect(aborted.md).not.toContain("半截回答内容");
    } finally {
      env.restoreUrl();
    }
  });
});
