import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { buildStockDiagnosisMarkdown, sanitizeAiConclusion } from "@/lib/stockDiagnosisMarkdown";
import { renderStockDiagnosisPoster } from "@/lib/stockDiagnosisPoster";
import { useCopilotPinStore } from "@/stores/copilotPinStore";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";
import { buildPreTradeRiskChecklist } from "../riskChecklistModel";
import { computeVisibleVpvr } from "../vpvrCalc";
import { withLiveCandle } from "../klineSeries";
import { StockShareExportPopover } from "../StockShareExportPopover";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";
import { CopilotPinTray } from "../CopilotPinTray";
import { RightCopilotPane } from "../RightCopilotPane";
import { CenterChartTerminal } from "../CenterChartTerminal";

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

const streamDiagnosisMock = vi.hoisted(() => vi.fn(() => new Promise<void>(() => {})));
const mockChartQuote = vi.hoisted(() => ({ current: null as UniversalKlineResponse | null }));
const capturedConv = vi.hoisted(() => ({
  last: null as null | { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string },
}));

vi.mock("../copilotStream", () => ({ streamDiagnosis: streamDiagnosisMock }));
vi.mock("../useChartQuote", () => ({
  useChartQuote: () => ({ data: mockChartQuote.current, busy: false, failed: false, reload: { current: () => {} } }),
}));
vi.mock("../ProKlineChart", () => ({ ProKlineChart: () => null }));
vi.mock("../StockQuoteHeader", () => ({ StockQuoteHeader: () => null }));
vi.mock("../ChartControls", () => ({
  ChartToolbar: ({ trailing }: { trailing?: React.ReactNode }) => React.createElement("div", null, trailing),
  ChartTools: () => null,
}));
vi.mock("@/components/advisor/useChatModels", () => ({
  useChatModels: () => ({ modelId: "auto", models: [], setModelId: () => {} }),
}));
vi.mock("@/hooks/useAuthRedirect", () => ({ useGuestAuthGate: () => vi.fn() }));
vi.mock("@/hooks/useQuoteClock", () => ({ useQuoteClock: () => new Date("2026-12-28T14:50:10+08:00") }));
vi.mock("@/components/shared/QuickStockNotes", () => ({ QuickStockNotes: () => null }));
vi.mock("../MainlineDetail", () => ({ MainlineAssistant: () => null }));
vi.mock("../StockIntelTab", () => ({ StockIntelTab: () => null }));
vi.mock("../CopilotConversation", () => ({
  CopilotConversation: (props: { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string }) => {
    capturedConv.last = props;
    return React.createElement("div", { "data-mock-conv": props.symbol }, props.pinTray ?? null);
  },
}));

const USER_A = { user_id: "u-r1-a", username: "a", display_name: "甲", role: "trader" as const };
const USER_B = { user_id: "u-r1-b", username: "b", display_name: "乙", role: "trader" as const };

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
    latest_turnover_yi: 0.5, latest_turnover_date: "2026-12-28",
    ...overrides,
  };
}

function makeBar(iso: string, h: number, l: number, c: number, turnoverYi = 10): UniversalKlineBar {
  return {
    iso, o: c, h, l, c, prev: c, pctChg: 0, turnoverYi, turnoverKnown: true, hasTrades: true,
    vMult: 1, ma5: c, ma10: c, ma20: c, ma60: c, bollU: h, bollL: l, dif: 0, dea: 0, macd: 0,
  };
}

function findBtn(spy: { mock: { calls: unknown[][] } }, testId: string) {
  return spy.mock.calls.find(
    ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === testId
  );
}

function createCanvasHarness(opts: { deferToBlob?: boolean; throwOnDrawImage?: boolean } = {}) {
  const drawnTexts: string[] = [];
  const createdUrls: string[] = [];
  const clickedDownloads: string[] = [];
  let saveCount = 0;
  let restoreCount = 0;
  let pendingBlobCb: ((blob: Blob | null) => void) | null = null;
  const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x01]);

  const fakeCtx = {
    scale: vi.fn(), fillRect: vi.fn(),
    fillText: vi.fn((text: string) => drawnTexts.push(String(text))),
    measureText: vi.fn((text: string) => ({ width: String(text).length * 9 })),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    beginPath: vi.fn(), roundRect: vi.fn(), rect: vi.fn(), arc: vi.fn(),
    fill: vi.fn(), stroke: vi.fn(),
    save: vi.fn(() => { saveCount += 1; }),
    restore: vi.fn(() => { restoreCount += 1; }),
    clip: vi.fn(),
    drawImage: vi.fn(() => {
      if (opts.throwOnDrawImage) throw new Error("drawImage failed");
    }),
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textAlign: "left",
  };
  const fakeCanvas = {
    width: 0, height: 0, isConnected: false,
    getContext: vi.fn(() => fakeCtx),
    toBlob: vi.fn((cb: (blob: Blob | null) => void) => {
      if (opts.deferToBlob) pendingBlobCb = cb;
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
  URL.createObjectURL = vi.fn(() => { const u = `blob:r1-${createdUrls.length + 1}`; createdUrls.push(u); return u; });
  URL.revokeObjectURL = vi.fn();
  return {
    drawnTexts, createdUrls, clickedDownloads,
    getSaveCount: () => saveCount,
    getRestoreCount: () => restoreCount,
    resolveDeferredBlob: () => pendingBlobCb?.(new Blob([pngBytes], { type: "image/png" })),
    restoreUrl: () => { URL.createObjectURL = origCreate; URL.revokeObjectURL = origRevoke; },
  };
}

const initialDesk = useTerminalStore.getState();

beforeEach(() => {
  vi.stubGlobal("React", React);
  streamDiagnosisMock.mockClear();
  mockChartQuote.current = null;
  capturedConv.last = null;
  useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().setAuth(USER_A, "tok-a");
  useTerminalStore.setState({
    ...initialDesk,
    activeSymbol: "600519.SH", rightTab: "copilot", lockedCopilotSymbol: null,
    klinePeriod: "day", klineRange: "1y", klineAdjustMode: "qfq", showChip: true,
    privacyMode: false, hideSymbols: false, hideResearch: false, agentMessages: [], toasts: [],
  });
  useRealtimeTickStore.setState({ liveTicks: {} });
});

afterEach(() => {
  useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(initialDesk);
  useRealtimeTickStore.setState({ liveTicks: {} });
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("PGC-S64 O3 R1 · 根治 Codex R0 全部 1 P0 / 5 P1", () => {
  it("P0-1: toBlob 异步挂起期间开启 privacyMode 或切号必须中止下载（0 createObjectURL / 0 click），且单开 privacyMode 无代码泄露", async () => {
    const env = createCanvasHarness({ deferToBlob: true });
    try {
      // Case A: privacyMode flips true while toBlob is pending
      const spyA = vi.spyOn(React, "createElement");
      renderToStaticMarkup(<StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={2} />);
      const pngPromiseA = (findBtn(spyA, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
      spyA.mockRestore();
      useTerminalStore.setState({ privacyMode: true });
      env.resolveDeferredBlob();
      await pngPromiseA;
      expect(env.createdUrls).toHaveLength(0);
      expect(env.clickedDownloads).toHaveLength(0);

      // Case B: account switches while toBlob is pending
      useTerminalStore.setState({ privacyMode: false });
      const spyB = vi.spyOn(React, "createElement");
      renderToStaticMarkup(<StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={2} />);
      const pngPromiseB = (findBtn(spyB, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
      spyB.mockRestore();
      useAuthStore.getState().setAuth(USER_B, "tok-b");
      env.resolveDeferredBlob();
      await pngPromiseB;
      expect(env.createdUrls).toHaveLength(0);
      expect(env.clickedDownloads).toHaveLength(0);

      // Case C: privacyMode alone must never leak stock code or name in popover/toast
      useTerminalStore.setState({ privacyMode: true, hideSymbols: false, hideResearch: false, toasts: [] });
      const htmlPrivacy = renderToStaticMarkup(
        <StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={2} />
      );
      expect(htmlPrivacy).toContain("隐私遮挡模式下已暂停导出与复制");
      expect(htmlPrivacy).not.toContain("600519");
      expect(htmlPrivacy).not.toContain("贵州茅台");
    } finally {
      env.restoreUrl();
    }
  });

  it("P1-1: 实时 0.50亿 1高危 Pin 绝不混入 2026-11-27 历史 4亿 0高危体检提问", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), makeFundamentals({ latest_turnover_yi: 0.5 }));
    qc.setQueryData(
      fundamentalsQueryKey("600519.SH", "2026-11-27", USER_A.user_id),
      makeFundamentals({ as_of: "2026-11-27", trade_date: "2026-11-27", latest_turnover_yi: 4.0, latest_turnover_date: "2026-11-27" })
    );

    // 1. Pin live 0.50亿 (1 high-risk)
    const spyLive = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    (findBtn(spyLive, "risk-checklist-pin-btn")![1] as { onClick: () => void }).onClick();
    spyLive.mockRestore();
    expect(renderToStaticMarkup(<CopilotPinTray symbol="600519.SH" />)).toContain("1高危");

    // 2. Render historical 2026-11-27 card (4.0亿, 0 high-risk) -> must NOT appear pinned & deep-check prompt must NOT inherit live 1高危 pin
    let historicalPrompt = "";
    const spyHist = vi.spyOn(React, "createElement");
    const histHtml = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard
          symbol="600519.SH"
          stockName="贵州茅台"
          asOfDay="2026-11-27"
          onAskDeepCheck={(q) => { historicalPrompt = q; }}
        />
      </QueryClientProvider>
    );
    expect(histHtml).toMatch(/data-testid="risk-checklist-pin-btn"[^>]*aria-pressed="false"/);
    (findBtn(spyHist, "risk-checklist-ask-ai")![1] as { onClick: () => void }).onClick();
    spyHist.mockRestore();
    expect(historicalPrompt).toContain("0 项高危");

    // 3. Confirm external historical question inside RightCopilotPane -> request body MUST NOT contain future live 0.50亿 / 1高危
    const spyPane = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={historicalPrompt} target="600519.SH" externalQuestionDay="2026-11-27" onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    const confirmBtn = spyPane.mock.calls.find(
      ([tag, props, child]) => tag === "button" && child === "确认提问" && typeof (props as { onClick?: unknown })?.onClick === "function"
    );
    expect(confirmBtn).toBeTruthy();
    (confirmBtn![1] as { onClick: () => void }).onClick();
    spyPane.mockRestore();

    expect(streamDiagnosisMock).toHaveBeenCalledTimes(1);
    const [reqBody] = streamDiagnosisMock.mock.calls[0] as unknown as [{ question: string }];
    expect(reqBody.question).not.toContain("0.50亿");
    expect(reqBody.question).not.toContain("1高危");
  });

  it("P1-2: 周K 5亿 / 月K 20亿聚合额绝不覆盖日线流动性，Markdown 与 PNG 均严格保持后端日线 0.50亿 高危", async () => {
    const env = createCanvasHarness();
    const writeText = vi.fn(async (_t: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), makeFundamentals({ latest_turnover_yi: 0.5 }));
      // Even if a stale week/month quote exists, liquidity must use daily fundamentals 0.50亿
      for (const [period, aggTurnover] of [["week", 5.0], ["month", 20.0]] as const) {
        env.drawnTexts.length = 0;
        writeText.mockClear();
        useTerminalStore.setState({ klinePeriod: period });
        const spy = vi.spyOn(React, "createElement");
        renderToStaticMarkup(
          <QueryClientProvider client={qc}>
            <StockShareExportPopover
              defaultOpen
              symbol="600519.SH"
              name="贵州茅台"
              price={1520}
              pctChg={1.2}
              turnoverYi={aggTurnover}
              periodLabel={period === "week" ? "周K" : "月K"}
            />
          </QueryClientProvider>
        );
        await (findBtn(spy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
        await (findBtn(spy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
        spy.mockRestore();

        const md = String(writeText.mock.calls[0]?.[0] ?? "");
        expect(md).toContain("[高危] **日内流动性**：0.50亿");
        expect(md).not.toContain(`${aggTurnover.toFixed(2)}亿（成交额 ≥ 3亿`);
        expect(env.drawnTexts.some((t) => t.includes("0.50亿"))).toBe(true);
        expect(env.drawnTexts.some((t) => t.includes("1 项高危"))).toBe(true);
      }
    } finally {
      env.restoreUrl();
    }
  });

  it("P1-3: 实时报价修正尾K后（旧收 9.6 -> 实时 10.4，高低 10.5/9.5），主图 VPVR、Markdown、PNG 与 Pin 获利盘统一约 90% 而非 10%", async () => {
    const env = createCanvasHarness();
    const writeText = vi.fn(async (_t: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      const rawBar = makeBar("2026-12-28", 10.5, 9.5, 9.6, 12);
      const liveTick = { symbol: "600519.SH", price: 10.4, pct_chg: 8.33, vwap: null, trade_date: "2026-12-28", synced_at: "2026-12-28T14:50:00+08:00" };
      const chartExpected = computeVisibleVpvr(withLiveCandle([rawBar], "600519.SH", liveTick), null, null, 32)!;
      expect(chartExpected.profitRatioPct).toBeCloseTo(90, 0);

      mockChartQuote.current = {
        symbol: "600519.SH", code: "600519", name: "贵州茅台", industry: "白酒", period: "day",
        latest_trade_date: "2026-12-28", data_origin: "live", is_closed_final: false, adj_applied: false,
        quote: { price: 9.6, prevClose: 9.6, open: 9.6, high: 10.5, low: 9.5, pctChg: 0, turnoverYi: 12, turnoverKnown: true, volMult: 1, ma5: 9.6, ma10: 9.6 },
        bars: [rawBar], intraday_bars: [], chip_bins: [],
      } as unknown as UniversalKlineResponse;
      useRealtimeTickStore.setState({ liveTicks: { "600519.SH": liveTick } });

      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const spy = vi.spyOn(React, "createElement");
      renderToStaticMarkup(
        <QueryClientProvider client={qc}>
          <CenterChartTerminal onAskAgent={() => {}} />
        </QueryClientProvider>
      );
      // 1. Trigger VPVR Pin button
      const vpvrBtn = findBtn(spy, "pin-vpvr-btn");
      expect(vpvrBtn).toBeTruthy();
      (vpvrBtn![1] as { onClick: () => void }).onClick();
      const pinned = useCopilotPinStore.getState().getPins("600519.SH");
      expect(pinned[0]?.factText).toContain("90.0%");
      expect(pinned[0]?.factText).not.toContain("10.0%");

      // 2. Check StockShareExportPopover props passed by CenterChartTerminal (Markdown + PNG)
      const shareCall = spy.mock.calls.find(([comp]) => comp === StockShareExportPopover);
      expect(shareCall).toBeTruthy();
      const shareProps = shareCall![1] as React.ComponentProps<typeof StockShareExportPopover>;
      const vpvrFromShare = shareProps.getVpvrSummary?.();
      expect(vpvrFromShare?.profitRatioPct).toBeCloseTo(chartExpected.profitRatioPct, 1);

      const md = buildStockDiagnosisMarkdown({ symbol: "600519.SH", name: "贵州茅台", vpvr: vpvrFromShare });
      expect(md).toContain("90.0%");
      renderStockDiagnosisPoster({ symbol: "600519.SH", name: "贵州茅台", vpvr: vpvrFromShare }, { opticTheme: "midnight" });
      expect(env.drawnTexts.some((t) => t.includes("90.0%"))).toBe(true);
      spy.mockRestore();
    } finally {
      env.restoreUrl();
    }
  });

  it("P1-4: 已停止消息、HTTP 429 限流报错与未闭合 <think> 残留全部被拒收并诚实输出「尚未生成 AI 诊断」", async () => {
    const writeText = vi.fn(async (_t: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });

    expect(sanitizeAiConclusion("<think>只写了思考过程没有闭合标签")).toBe("");
    expect(sanitizeAiConclusion("有效结论前段<think>尾部泄漏的未闭合思考")).toBe("有效结论前段");

    const invalidCases = [
      { id: "m1", agent: "个股诊股助手", role: "assistant" as const, symbol: "600519.SH", content: "已停止本次诊股。", engineMode: "诊股提示", ts: "10:00" },
      { id: "m2", agent: "个股诊股助手", role: "assistant" as const, symbol: "600519.SH", content: "当前时段诊股次数已达上限，请稍后再试。", engineMode: "额度提示", ts: "10:01" },
      { id: "m3", agent: "个股诊股助手", role: "assistant" as const, symbol: "600519.SH", content: "<think>正在推理筹码结构与资金流...", engineMode: "live", ts: "10:02" },
    ];

    for (const badMsg of invalidCases) {
      writeText.mockClear();
      useTerminalStore.setState({ agentMessages: [badMsg] });
      const spy = vi.spyOn(React, "createElement");
      renderToStaticMarkup(<StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520} pctChg={1} />);
      await (findBtn(spy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
      spy.mockRestore();

      const md = String(writeText.mock.calls[0]?.[0] ?? "");
      expect(md).toContain("尚未生成 AI 诊断");
      expect(md).not.toContain("已停止本次诊股");
      expect(md).not.toContain("次数已达上限");
      expect(md).not.toContain("正在推理筹码结构");
    }
  });

  it("P1-5: 300x150 全透明空画布准确降级纯数据卡片，且 drawImage 抛错必调 ctx.restore() 不裁掉后续风控与页脚", () => {
    const checklist = buildPreTradeRiskChecklist(makeFundamentals({ latest_turnover_yi: 0.5 }), null, null);
    const ctxData = {
      symbol: "600519.SH", name: "贵州茅台", price: 1520, pctChg: 1.5,
      checklist, aiConclusion: "缩量回踩支撑位观察承接。",
    };

    // Case A: 300x150 all-transparent unpainted canvas -> must degrade to Data Card mode
    const envBlank = createCanvasHarness();
    try {
      const blankChart = {
        width: 300,
        height: 150,
        getContext: () => ({
          getImageData: (_x: number, _y: number, w: number, h: number) => ({
            data: new Uint8ClampedArray(w * h * 4),
          }),
        }),
      } as unknown as HTMLCanvasElement;
      renderStockDiagnosisPoster(ctxData, { opticTheme: "midnight", chartCanvas: blankChart });
      expect(envBlank.drawnTexts.some((t) => t.includes("数据简报卡片模式"))).toBe(true);
    } finally {
      envBlank.restoreUrl();
    }

    // Case B: drawImage throws -> ctx.restore() MUST match ctx.save() and risk/AI/disclaimer footer MUST still draw
    const envThrow = createCanvasHarness({ throwOnDrawImage: true });
    try {
      const paintedChart = {
        width: 800,
        height: 400,
        getContext: () => ({
          getImageData: () => ({ data: new Uint8ClampedArray([255, 0, 0, 255]) }),
        }),
      } as unknown as HTMLCanvasElement;
      renderStockDiagnosisPoster(ctxData, { opticTheme: "midnight", chartCanvas: paintedChart });
      expect(envThrow.getSaveCount()).toBeGreaterThan(0);
      expect(envThrow.getRestoreCount()).toBe(envThrow.getSaveCount());
      expect(envThrow.drawnTexts.some((t) => t.includes("数据简报卡片模式"))).toBe(true);
      expect(envThrow.drawnTexts.some((t) => t.includes("交易前 8 项风控体检矩阵"))).toBe(true);
      expect(envThrow.drawnTexts.some((t) => t.includes("缩量回踩支撑位观察承接"))).toBe(true);
      expect(envThrow.drawnTexts.some((t) => t.includes("本内容仅供参考，不构成投资建议"))).toBe(true);
    } finally {
      envThrow.restoreUrl();
    }
  });
});
