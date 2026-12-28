import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { IntelStockDossier } from "@/types/intel";
import type { KlineMarkerItem, KlineMarkersPayload } from "@/types/terminal";
import { buildPreTradeRiskChecklist } from "../riskChecklistModel";
import { StockRiskChecklistCard } from "../StockRiskChecklistCard";
import { KlineMarkerCard } from "../KlineMarkerCard";
import { RightCopilotPane } from "../RightCopilotPane";

const streamDiagnosisMock = vi.hoisted(() => vi.fn(() => new Promise<void>(() => {})));
const openGateMock = vi.hoisted(() => vi.fn());
const capturedConv = vi.hoisted(() => ({
  last: null as null | { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string },
}));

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

vi.mock("../copilotStream", () => ({ streamDiagnosis: streamDiagnosisMock }));
vi.mock("@/components/advisor/useChatModels", () => ({
  useChatModels: () => ({ modelId: "auto", models: [], setModelId: () => {} }),
}));
vi.mock("@/hooks/useAuthRedirect", () => ({ useGuestAuthGate: () => openGateMock }));
vi.mock("@/components/shared/QuickStockNotes", () => ({ QuickStockNotes: () => null }));
vi.mock("../MainlineDetail", () => ({ MainlineAssistant: () => null }));
vi.mock("../StockIntelTab", () => ({ StockIntelTab: () => null }));
vi.mock("../CopilotConversation", () => ({
  CopilotConversation: (props: { onAsk: (q: string) => boolean; pinTray?: React.ReactNode; symbol: string }) => {
    capturedConv.last = props;
    return React.createElement("div", { "data-mock-conversation": props.symbol }, props.pinTray ?? null);
  },
}));

async function tryImport<T>(segments: string[]): Promise<T | null> {
  try {
    return (await import(/* @vite-ignore */ segments.join("/"))) as T;
  } catch {
    return null;
  }
}

const loadMd = () => tryImport<typeof import("../../../lib/stockDiagnosisMarkdown")>(["..", "..", "..", "lib", "stockDiagnosisMarkdown"]);
const loadPoster = () => tryImport<typeof import("../../../lib/stockDiagnosisPoster")>(["..", "..", "..", "lib", "stockDiagnosisPoster"]);
const loadPinStore = () => tryImport<typeof import("../../../stores/copilotPinStore")>(["..", "..", "..", "stores", "copilotPinStore"]);
const loadShare = () => tryImport<typeof import("../StockShareExportPopover")>(["..", "StockShareExportPopover"]);
const loadPinTray = () => tryImport<typeof import("../CopilotPinTray")>(["..", "CopilotPinTray"]);

const USER_A = { user_id: "u-o3-alpha", username: "alpha", display_name: "甲", role: "trader" as const };
const USER_B = { user_id: "u-o3-beta", username: "beta", display_name: "乙", role: "trader" as const };
const USER_DEMO = { user_id: "user-demo-trader", username: "demo", display_name: "演示", role: "trader" as const };

const SAMPLE_FUNDAMENTALS: StockFundamentalsResponse = {
  symbol: "600519.SH", trade_date: "2026-12-28", as_of: null, is_st: false, is_suspended: false,
  suspend_reason: "", up_limit_price: 1650, down_limit_price: 1350, pe_ttm: 23.4, pb: 6.8, roe: 25.1,
  rev_yoy: 14.5, net_profit_yoy: 16.2,
  latest_forecast: { ann_date: "2026-12-20", type: "预增", p_change_min: 15, p_change_max: 25, summary: "" },
  recent_announcements: [{ date: "2026-12-22", title: "控股股东减持计划提示公告" }],
  risk_alerts: ["近期有减持公告"], source: "fundamental_snapshot", flow_5m: [], auction_ticks: [],
  chip_holders: null,
  capital_flow_5d: {
    days: [{ trade_date: "2026-12-28", main_net_yi: 1.85, sanitized: false }],
    main_net_5d_yi: 1.85, margin_net_5d_yi: 0.4, northbound_chg_5d: 0.2, sanitized_days: 0, trade_date_latest: "2026-12-28",
  },
  risk_items: [
    { key: "st_suspend", label: "ST / 停牌", status: "pass", value_text: "正常交易", detail_text: "非 ST 且未停牌" },
    { key: "earnings_forecast", label: "业绩预告", status: "pass", value_text: "预增", detail_text: "预增 15%~25%" },
    { key: "announcements_30d", label: "近 30 日排雷公告", status: "danger", value_text: "1条高危", detail_text: "存在减持提示" },
    { key: "chip_holders", label: "股东户数筹码", status: "warn", value_text: "户数微增", detail_text: "筹码略有分散" },
    { key: "capital_flow_5d", label: "近 5 日主力/融资/北向", status: "pass", value_text: "主力 +1.85亿", detail_text: "近5日净流入" },
    { key: "disclosure_window", label: "财报披露窗口", status: "pass", value_text: "35天后", detail_text: "暂无临近披露窗口" },
  ],
  latest_turnover_yi: 42.5, latest_turnover_date: "2026-12-28",
};

const SAMPLE_ANOMALY: NonNullable<IntelStockDossier["anomaly"]> = {
  trade_date: "2026-12-28", anomaly_type: "异动情景推演", dev_10d_pct: 12.4, dev_30d_pct: 20.1,
  room_to_trigger_pct: 62.5, risk_level: "SAFE", forecast_note: "监管偏离空间充裕",
};

const SAMPLE_MARKER: KlineMarkerItem = {
  date: "2026-12-28", kind: "lhb_buy", short_label: "龙虎买",
  title: "机构与一线游资合力净买", detail: "净买入 1.68 亿，换手充分",
  close: 1520.5, pct_chg: 9.98, top_seat: "呼家楼", auth_label: "高可信", auth_grade: "HIGH", net_wan: 12500,
  seats: [{
    side: "BUY", trader_name: "呼家楼", seat_name: "中信证券北京呼家楼营业部",
    role_type: "一线游资", buy_wan: 13000, sell_wan: 500, net_wan: 12500,
    auth_grade: "HIGH", auth_label: "高可信", auth_reason: "历史席位高匹配",
  }],
};

const SAMPLE_MARKERS_PAYLOAD: KlineMarkersPayload = {
  symbol: "600519.SH", name: "贵州茅台", board_limit_pct: 10, bar_count: 120,
  summary: { zt_count: 1, zb_count: 0, lhb_count: 1, high_conf_lhb_count: 1, latest_dna_tag: "龙虎买" },
  markers: [SAMPLE_MARKER],
};

function createFakeCanvasEnv() {
  const drawnTexts: string[] = [];
  const drawImageCalls: unknown[][] = [];
  const toBlobCalls: string[] = [];
  const createdUrls: string[] = [];
  const revokedUrls: string[] = [];
  const pngBytes = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x01]);

  const fakeCtx = {
    scale: vi.fn(), fillRect: vi.fn(),
    fillText: vi.fn((text: string) => drawnTexts.push(String(text))),
    measureText: vi.fn((text: string) => ({ width: String(text).length * 9 })),
    createLinearGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    createRadialGradient: vi.fn(() => ({ addColorStop: vi.fn() })),
    beginPath: vi.fn(), roundRect: vi.fn(), rect: vi.fn(), arc: vi.fn(),
    fill: vi.fn(), stroke: vi.fn(), save: vi.fn(), restore: vi.fn(), clip: vi.fn(),
    drawImage: vi.fn((...args: unknown[]) => drawImageCalls.push(args)),
    fillStyle: "", strokeStyle: "", lineWidth: 1, font: "", textAlign: "left",
  };
  const fakeCanvas = {
    width: 0, height: 0, isConnected: false,
    getContext: vi.fn(() => fakeCtx),
    toBlob: vi.fn((cb: (blob: Blob | null) => void, type?: string) => {
      toBlobCalls.push(type ?? "image/png");
      cb(new Blob([pngBytes], { type: "image/png" }));
    }),
  };
  vi.stubGlobal("document", {
    createElement: vi.fn((tag: string) => (tag === "canvas" ? fakeCanvas : { href: "", download: "", style: { display: "" }, click: vi.fn() })),
    body: { appendChild: vi.fn(), removeChild: vi.fn() },
    addEventListener: vi.fn(), removeEventListener: vi.fn(),
  });
  const origCreate = URL.createObjectURL;
  const origRevoke = URL.revokeObjectURL;
  URL.createObjectURL = vi.fn(() => { const u = `blob:o3-${createdUrls.length + 1}`; createdUrls.push(u); return u; });
  URL.revokeObjectURL = vi.fn((u: string) => { revokedUrls.push(u); });
  return {
    fakeCanvas, drawnTexts, drawImageCalls, toBlobCalls, createdUrls, revokedUrls,
    restoreUrl: () => { URL.createObjectURL = origCreate; URL.revokeObjectURL = origRevoke; },
  };
}

function findButton(spy: { mock: { calls: unknown[][] } }, testId: string) {
  return spy.mock.calls.find(
    ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["data-testid"] === testId
  );
}

const initialDesk = useTerminalStore.getState();

beforeEach(() => {
  vi.stubGlobal("React", React);
  streamDiagnosisMock.mockClear();
  openGateMock.mockClear();
  capturedConv.last = null;
  useAuthStore.getState().setAuth(USER_A, "tok-alpha");
  useTerminalStore.setState({
    ...initialDesk,
    activeSymbol: "600519.SH", rightTab: "copilot", lockedCopilotSymbol: null,
    privacyMode: false, hideSymbols: false, hideResearch: false, agentMessages: [], toasts: [],
  });
});

afterEach(async () => {
  const pinMod = await loadPinStore();
  pinMod?.useCopilotPinStore.getState().clearAll();
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState(initialDesk);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("PGC-S64 O3 · Markdown 简报与 2× PNG 海报渲染", () => {
  it("生成含 O2 风控、筹码分布、脱敏 AI 结论、上海时间与免责声明的 Markdown，缺项诚实降级", async () => {
    const mdMod = await loadMd();
    expect(mdMod, "stockDiagnosisMarkdown 模块应存在").not.toBeNull();
    const checklist = buildPreTradeRiskChecklist(SAMPLE_FUNDAMENTALS, { turnoverYi: 42.5 }, SAMPLE_ANOMALY);
    const full = mdMod!.buildStockDiagnosisMarkdown({
      symbol: "600519.SH", name: "贵州茅台", industry: "白酒", price: 1520.5, pctChg: 2.35,
      turnoverYi: 42.5, tradeDate: "2026-12-28", periodLabel: "日K", adjustLabel: "前复权",
      vpvr: { pocPrice: 1495.2, profitRatioPct: 78.4, avgCost: 1480.6, valPrice: 1450, vahPrice: 1530 },
      checklist,
      aiConclusion: "<think>内部推导</think>[ACTION_CARD:band]量价齐升，回踩 5 日线承接稳健。",
      generatedAt: "2026-12-28T01:30:00Z",
    });

    expect(full).toContain("# 贵州茅台（600519.SH）单股诊断简报");
    expect(full).toContain("¥1520.50");
    expect(full).toContain("+2.35%");
    expect(full).toContain("78.4%");
    expect(full).toContain("¥1495.20");
    expect(full).toContain("1 项高危 · 1 项留意 · 6 项通过");
    expect(full).toContain("[高危] **近 30 日排雷公告**");
    expect(full).toContain("量价齐升，回踩 5 日线承接稳健。");
    expect(full).not.toContain("<think>");
    expect(full).not.toContain("ACTION_CARD");
    expect(full).toContain("2026-12-28 09:30:00 (上海时间)");
    expect(full).toContain("本内容仅供参考，不构成投资建议");

    const degraded = mdMod!.buildStockDiagnosisMarkdown({
      symbol: "300750.SZ", name: "宁德时代", price: Number.NaN, pctChg: Number.NaN,
      vpvr: null, checklist: null, aiConclusion: "   ",
    });
    expect(degraded).not.toContain("可见区间筹码分布");
    expect(degraded).toContain("尚未生成 AI 诊断");
    expect(degraded).not.toContain("NaN");
    expect(degraded).not.toContain("undefined");
  });

  it("PNG 海报在 takeScreenshot 有效与缺失降级两种路径均产 2× 非空 PNG Blob 且释放 ObjectURL", async () => {
    const posterMod = await loadPoster();
    expect(posterMod, "stockDiagnosisPoster 模块应存在").not.toBeNull();
    const env = createFakeCanvasEnv();
    try {
      const checklist = buildPreTradeRiskChecklist(SAMPLE_FUNDAMENTALS, { turnoverYi: 42.5 }, SAMPLE_ANOMALY);
      const ctxData = {
        symbol: "600519.SH", name: "贵州茅台", industry: "白酒", price: 1520.5, pctChg: 2.35,
        turnoverYi: 42.5, tradeDate: "2026-12-28",
        vpvr: { pocPrice: 1495.2, profitRatioPct: 78.4, avgCost: 1480.6 },
        checklist, aiConclusion: "回踩均线低吸为主，留意近期公告节奏。",
      };

      const resChart = await posterMod!.downloadStockDiagnosisPoster(ctxData, {
        opticTheme: "midnight", colorScheme: "red-up",
        chartCanvas: { width: 800, height: 420 } as unknown as HTMLCanvasElement, revokeDelayMs: 0,
      });
      expect(env.fakeCanvas.width).toBe(1920);
      expect(env.drawImageCalls).toHaveLength(1);
      expect(resChart.blob.size).toBeGreaterThan(0);
      expect(resChart.blob.type).toBe("image/png");
      expect(resChart.filename).toBe("PGC-AI_600519.SH_2026-12-28.png");
      expect(env.revokedUrls).toEqual(env.createdUrls);
      expect(env.drawnTexts.some((t) => t.includes("本内容仅供参考，不构成投资建议"))).toBe(true);
      expect(env.drawnTexts.some((t) => t.includes("NaN"))).toBe(false);

      env.drawImageCalls.length = 0;
      const resFallback = await posterMod!.downloadStockDiagnosisPoster(ctxData, {
        opticTheme: "daylight", colorScheme: "green-up",
        chartCanvas: { width: 0, height: 0 } as unknown as HTMLCanvasElement, revokeDelayMs: 0,
      });
      expect(env.drawImageCalls).toHaveLength(0);
      expect(resFallback.blob.size).toBeGreaterThan(0);
      expect(env.drawnTexts.some((t) => t.includes("数据简报卡片模式"))).toBe(true);
    } finally {
      env.restoreUrl();
    }
  });

  it("隐私遮挡态（hideSymbols / hideResearch）严格拦截 PNG 导出与 Markdown 复制（0 次调用）", async () => {
    const shareMod = await loadShare();
    expect(shareMod, "StockShareExportPopover 模块应存在").not.toBeNull();
    const { StockShareExportPopover } = shareMod!;
    const env = createFakeCanvasEnv();
    const writeText = vi.fn(async (_text: string) => {});
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      for (const flag of ["hideSymbols", "hideResearch"] as const) {
        useTerminalStore.setState({ hideSymbols: false, hideResearch: false, [flag]: true, toasts: [] });
        const elemSpy = vi.spyOn(React, "createElement");
        const htmlOpen = renderToStaticMarkup(
          <StockShareExportPopover defaultOpen symbol="600519.SH" name="贵州茅台" price={1520.5} pctChg={2.35} />
        );

        expect(htmlOpen).toContain("隐私遮挡模式下已暂停导出与复制");
        expect(htmlOpen).toMatch(/data-testid="export-diagnosis-png"[^>]*disabled=""/);
        expect(htmlOpen).toMatch(/data-testid="copy-diagnosis-markdown"[^>]*disabled=""/);
        await (findButton(elemSpy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
        await (findButton(elemSpy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
        elemSpy.mockRestore();
      }
      expect(env.toBlobCalls).toHaveLength(0);
      expect(env.createdUrls).toHaveLength(0);
      expect(writeText).toHaveBeenCalledTimes(0);

      // Non-privacy mode succeeds on both Markdown copy and PNG export
      useTerminalStore.setState({ hideSymbols: false, hideResearch: false, privacyMode: false });
      const okSpy = vi.spyOn(React, "createElement");
      renderToStaticMarkup(
        <StockShareExportPopover
          defaultOpen
          symbol="600519.SH"
          name="贵州茅台"
          price={1520.5}
          pctChg={2.35}
          getVpvrSummary={() => ({ pocPrice: 1495.2, profitRatioPct: 78.4, avgCost: 1480.6 })}
        />
      );
      await (findButton(okSpy, "copy-diagnosis-markdown")![1] as { onClick: () => Promise<void> }).onClick();
      await (findButton(okSpy, "export-diagnosis-png")![1] as { onClick: () => Promise<void> }).onClick();
      okSpy.mockRestore();
      expect(writeText).toHaveBeenCalledTimes(1);
      expect(String(writeText.mock.calls[0][0])).toContain("# 贵州茅台（600519.SH）单股诊断简报");
      expect(env.toBlobCalls).toHaveLength(1);
    } finally {
      env.restoreUrl();
    }
  });
});

describe("PGC-S64 O3 · copilotPinStore 隔离不变量与真实 React 联动", () => {
  it("严格强制上限 4 枚、同项幂等覆盖、切股隔离、切号/登出/切演示态自动清空", async () => {
    const pinMod = await loadPinStore();
    expect(pinMod, "copilotPinStore 模块应存在").not.toBeNull();
    const store = pinMod!.useCopilotPinStore.getState();

    expect(store.pinItem({ id: "vpvr", symbol: "600519.SH", kind: "vpvr", label: "筹码1", factText: "获利70%" }).ok).toBe(true);
    expect(store.pinItem({ id: "vpvr", symbol: "600519.sh", kind: "vpvr", label: "筹码2", factText: "获利78%" })).toMatchObject({ ok: true, replaced: true });
    expect(pinMod!.useCopilotPinStore.getState().getPins("600519.SH")).toHaveLength(1);
    expect(pinMod!.useCopilotPinStore.getState().getPins("600519.SH")[0].factText).toBe("获利78%");

    expect(store.pinItem({ id: "r1", symbol: "600519.SH", kind: "range", label: "测距", factText: "5日+12%" }).ok).toBe(true);
    expect(store.pinItem({ id: "pretrade-8", symbol: "600519.SH", kind: "risk", label: "风控", factText: "1高危" }).ok).toBe(true);
    expect(store.pinItem({ id: "lhb-1", symbol: "600519.SH", kind: "lhb", label: "龙虎", factText: "呼家楼+1.2亿" }).ok).toBe(true);
    expect(store.pinItem({ id: "lhb-2", symbol: "600519.SH", kind: "lhb", label: "龙虎2", factText: "溢出" })).toEqual({ ok: false, reason: "limit" });
    expect(pinMod!.useCopilotPinStore.getState().getPins("600519.SH")).toHaveLength(4);
    expect(pinMod!.useCopilotPinStore.getState().getPins("300750.SZ")).toHaveLength(0);

    const composed = pinMod!.composeQuestionWithPins("请综合判断低吸性价比", pinMod!.useCopilotPinStore.getState().getPins("600519.SH"), 400);
    expect(composed).toContain("[已挂载盘面事实]");
    expect(composed).toContain("获利78%");
    expect(composed.length).toBeLessThanOrEqual(400);
    expect(pinMod!.composeQuestionWithPins(composed, pinMod!.useCopilotPinStore.getState().getPins("600519.SH"), 400)).toBe(composed);

    useAuthStore.getState().setAuth(USER_B, "tok-beta");
    expect(pinMod!.useCopilotPinStore.getState().getPins("600519.SH")).toHaveLength(0);

    expect(pinMod!.useCopilotPinStore.getState().pinItem({ id: "p1", symbol: "300750.SZ", kind: "risk", label: "风控", factText: "安全" }).ok).toBe(true);
    useAuthStore.getState().clearAuth();
    expect(pinMod!.useCopilotPinStore.getState().getPins("300750.SZ")).toHaveLength(0);

    useAuthStore.getState().setAuth(USER_A, "tok-alpha");
    expect(pinMod!.useCopilotPinStore.getState().pinItem({ id: "p2", symbol: "600519.SH", kind: "risk", label: "风控", factText: "留意" }).ok).toBe(true);
    useAuthStore.getState().setAuth(USER_DEMO, "demo-tok");
    expect(pinMod!.useCopilotPinStore.getState().getPins("600519.SH")).toHaveLength(0);
    expect(pinMod!.useCopilotPinStore.getState().pinItem({ id: "p3", symbol: "600519.SH", kind: "risk", label: "风控", factText: "禁止" })).toEqual({
      ok: false, reason: "readonly",
    });
  });

  it("真实挂载 StockRiskChecklistCard + KlineMarkerCard + ChartFactPinBar + CopilotPinTray + RightCopilotPane 走通全链路与游客 0 发流", async () => {
    const pinTrayMod = await loadPinTray();
    expect(pinTrayMod, "CopilotPinTray 模块应存在").not.toBeNull();
    const { CopilotPinTray, ChartFactPinBar } = pinTrayMod!;
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(fundamentalsQueryKey("600519.SH", null, USER_A.user_id), SAMPLE_FUNDAMENTALS);

    // 1. Click Pin on StockRiskChecklistCard
    const spyRisk = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <StockRiskChecklistCard symbol="600519.SH" stockName="贵州茅台" anomaly={SAMPLE_ANOMALY} onAskDeepCheck={() => {}} />
      </QueryClientProvider>
    );
    const riskPinBtn = findButton(spyRisk, "risk-checklist-pin-btn");
    expect(riskPinBtn, "StockRiskChecklistCard 应渲染钉选按钮").toBeTruthy();
    (riskPinBtn![1] as { onClick: () => void }).onClick();
    spyRisk.mockRestore();

    // 2. Click Pin on KlineMarkerCard + ChartFactPinBar (VPVR)
    const spyMarker = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <KlineMarkerCard payload={SAMPLE_MARKERS_PAYLOAD} selectedMarker={SAMPLE_MARKER} onSelectMarker={() => {}} />
      </QueryClientProvider>
    );
    (findButton(spyMarker, "kline-marker-pin-btn")![1] as { onClick: () => void }).onClick();
    spyMarker.mockRestore();

    const spyBar = vi.spyOn(React, "createElement");
    renderToStaticMarkup(
      <ChartFactPinBar
        symbol="600519.SH"
        showChip
        getVpvr={() => ({ pocPrice: 1495.2, profitRatioPct: 78.4, avgCost: 1480.6 })}
        measureResult={{
          startIndex: 0, endIndex: 4, startIso: "2026-12-22", endIso: "2026-12-28",
          barCount: 5, barCountLabel: "5 交易日", startClose: 1450, endClose: 1520.5,
          deltaPrice: 70.5, deltaPct: 4.86, highestHigh: 1530, lowestLow: 1440,
          amplitudePct: 6.25, maxDrawdownPct: -1.8, totalTurnoverYi: 190,
          knownTurnoverBars: 5, partialTurnover: false,
        }}
      />
    );
    (findButton(spyBar, "pin-vpvr-btn")![1] as { onClick: () => void }).onClick();
    (findButton(spyBar, "pin-range-btn")![1] as { onClick: () => void }).onClick();
    spyBar.mockRestore();

    // 3. Verify CopilotPinTray shows 4/4 chips on 600519.SH and empty on 300750.SZ
    const trayA = renderToStaticMarkup(<CopilotPinTray symbol="600519.SH" />);
    expect(trayA).toContain('data-testid="copilot-pin-tray"');
    expect(trayA).toContain("4/4");
    expect(trayA).toContain("风控");
    expect(trayA).toContain("龙虎");
    expect(trayA).toContain("筹码");
    expect(trayA).toContain("测距");
    expect(renderToStaticMarkup(<CopilotPinTray symbol="300750.SZ" />)).toBe("");

    // 4. Mount RightCopilotPane on 600519.SH -> submit question -> pinned facts injected!
    const paneHtml = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(paneHtml).toContain('data-testid="copilot-pin-tray"');
    expect(capturedConv.last!.onAsk("请判断次日能否低吸？")).toBe(true);
    expect(streamDiagnosisMock).toHaveBeenCalledTimes(1);
    const [reqA] = streamDiagnosisMock.mock.calls[0] as unknown as [{ symbol: string; question: string }];
    expect(reqA.symbol).toBe("600519.SH");
    expect(reqA.question).toContain("[已挂载盘面事实]");
    expect(reqA.question).toContain("8项风控");
    expect(reqA.question).toContain("呼家楼");
    expect(reqA.question).toContain("获利盘78.4%");
    expect(reqA.question.length).toBeLessThanOrEqual(400);

    // 5. Switch activeSymbol to 300750.SZ -> stock A facts NEVER leak into stock B
    streamDiagnosisMock.mockClear();
    useTerminalStore.setState({ activeSymbol: "300750.SZ" });
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedConv.last!.onAsk("宁德时代怎么看？")).toBe(true);
    const [reqB] = streamDiagnosisMock.mock.calls[0] as unknown as [{ symbol: string; question: string }];
    expect(reqB.symbol).toBe("300750.SZ");
    expect(reqB.question).toBe("宁德时代怎么看？");

    // 6. Read-only demo (isReadOnlySession=true even with token) & unauthenticated guest -> 0 stream calls!
    streamDiagnosisMock.mockClear();
    useAuthStore.getState().setAuth(USER_DEMO, "demo-token");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedConv.last!.onAsk("演示身份不应发流")).toBe(false);
    expect(streamDiagnosisMock).toHaveBeenCalledTimes(0);
    expect(openGateMock).toHaveBeenCalledTimes(1);

    useAuthStore.getState().clearAuth();
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedConv.last!.onAsk("游客不应发流")).toBe(false);
    expect(streamDiagnosisMock).toHaveBeenCalledTimes(0);
  });

  it("只读演示账号（user-demo-trader 持 token）在 RightCopilotPane 提问被强守卫拦截 0 次发流", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useAuthStore.getState().setAuth(USER_DEMO, "demo-token");
    renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <RightCopilotPane externalQuestion={null} target={null} onConsumedQuestion={() => {}} />
      </QueryClientProvider>
    );
    expect(capturedConv.last).not.toBeNull();
    expect(capturedConv.last!.onAsk("演示身份只读拦截验证")).toBe(false);
    expect(streamDiagnosisMock).toHaveBeenCalledTimes(0);
    expect(openGateMock).toHaveBeenCalledTimes(1);
  });
});
