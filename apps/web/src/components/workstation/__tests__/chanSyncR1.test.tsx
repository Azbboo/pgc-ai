import React from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { api } from "@/lib/api";
import { visiblePriceDigest } from "@/lib/chanAnchors";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { ApiError } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineResponse } from "@/types/terminal";

vi.mock("next/navigation", () => ({ useRouter: () => ({}), useSearchParams: () => new URLSearchParams() }));

// Minimal DOM harness so React 19 createRoot + act runs real effects & cleanups in Node Vitest.
class MiniNode {
  nodeType: number;
  parentNode: MiniEl | null = null;
  childNodes: MiniNode[] = [];
  nodeValue = "";
  constructor(nodeType: number) { this.nodeType = nodeType; }
  get ownerDocument() { return doc; }
  get firstChild(): MiniNode | null { return this.childNodes[0] ?? null; }
  get lastChild(): MiniNode | null { return this.childNodes.at(-1) ?? null; }
  get nextSibling(): MiniNode | null {
    if (!this.parentNode) return null;
    const i = this.parentNode.childNodes.indexOf(this);
    return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
  }
  get textContent(): string { return this.childNodes.length ? this.childNodes.map((c) => c.textContent).join("") : this.nodeValue; }
  set textContent(v: string) { this.nodeValue = String(v ?? ""); this.childNodes = []; }
}
class MiniEl extends MiniNode {
  tagName: string;
  attrs: Record<string, string> = {};
  listeners = new Map<string, Set<(e: unknown) => void>>();
  style: Record<string, string> = {};
  clientWidth = 300;
  clientHeight = 160;
  constructor(tag: string) { super(1); this.tagName = tag.toUpperCase(); }
  appendChild(c: MiniNode) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.childNodes.push(c); return c;
  }
  insertBefore(c: MiniNode, before: MiniNode | null) {
    if (!before) return this.appendChild(c);
    if (c.parentNode) c.parentNode.removeChild(c);
    const idx = this.childNodes.indexOf(before);
    c.parentNode = this;
    if (idx < 0) this.childNodes.push(c); else this.childNodes.splice(idx, 0, c);
    return c;
  }
  removeChild(c: MiniNode) {
    const i = this.childNodes.indexOf(c);
    if (i >= 0) this.childNodes.splice(i, 1);
    c.parentNode = null; return c;
  }
  setAttribute(k: string, v: string) { this.attrs[k] = String(v); }
  removeAttribute(k: string) { delete this.attrs[k]; }
  getAttribute(k: string) { return this.attrs[k] ?? null; }
  addEventListener(t: string, fn: (e: unknown) => void) {
    let s = this.listeners.get(t);
    if (!s) { s = new Set(); this.listeners.set(t, s); }
    s.add(fn);
  }
  removeEventListener(t: string, fn: (e: unknown) => void) { this.listeners.get(t)?.delete(fn); }
  getContext() { return new Proxy({}, { get: () => () => {} }); }
  getBoundingClientRect() { return { left: 0, top: 0, width: 300, height: 160, right: 300, bottom: 160 }; }
  findButton(label: string): MiniEl | null {
    if (this.tagName === "BUTTON" && this.textContent.includes(label)) return this;
    for (const c of this.childNodes) {
      if (c instanceof MiniEl) { const hit = c.findButton(label); if (hit) return hit; }
    }
    return null;
  }
}

let doc: Record<string, unknown>;
const SYMBOL = "600410.SH";
const user = { user_id: "u1", display_name: "甲", username: "alpha", role: "trader" as const };
const meta = { symbol: SYMBOL, period: "day" as const, adjustMode: "qfq" as const, adjApplied: false };
const chanKey = marketQueryKeys.chanStructure(SYMBOL, "day", "6m", "qfq");
const klineKey = marketQueryKeys.kline(SYMBOL, "day", "6m", "qfq");

function makeBars(dates: string[], close: number) {
  return dates.map((iso) => ({ iso, o: close, h: close, l: close, c: close, pctChg: 0, vol: 100, turnoverYi: 1, turnoverKnown: true, prev: close, ma5: close, ma10: close, ma20: close, ma60: close, dif: 0, dea: 0, macd: 0, vMult: 1 }));
}
function makeKline(dates: string[], close: number, patch: Record<string, unknown> = {}): UniversalKlineResponse {
  const bars = makeBars(dates, close);
  return {
    symbol: SYMBOL, period: "day", range: "6m", adjust_mode: "qfq", adj_applied: false,
    data_origin: "live", stale_reason: null, latest_trade_date: dates.at(-1)!, bar_count: bars.length, bars,
    ...patch,
  } as unknown as UniversalKlineResponse;
}
function makeChan(dates: string[], close: number, patch: Record<string, unknown> = {}): ChanOverlayResponse {
  const bars = makeBars(dates, close);
  return {
    symbol: SYMBOL, name: "样本", industry: "软件", period: "day", range: "6m", adjust_mode: "qfq", adj_applied: false,
    data_origin: "live", stale_reason: null, latest_trade_date: dates.at(-1)!, bar_count: bars.length,
    latest_bar_high: close, latest_bar_low: close, latest_bar_close: close, visible_price_digest: visiblePriceDigest(bars),
    strokes: [], pivots: [], signals: [], fractals: [], divergence_pairs: [], anchors: [], summary_cn: "ok", watch_note_cn: "",
    ...patch,
  } as unknown as ChanOverlayResponse;
}

const D3 = ["2026-12-07", "2026-12-08", "2026-12-09"];
const D4 = [...D3, "2026-12-10"];
let client: QueryClient;

function clickButton(btn: MiniEl) {
  const propKey = Object.keys(btn).find((k) => k.startsWith("__reactProps$"));
  const props = propKey ? (btn as unknown as Record<string, { onClick?: () => void }>)[propKey] : undefined;
  expect(props?.onClick).toBeTypeOf("function");
  props!.onClick!();
}

function mountMini(node: React.ReactElement = <ChanMiniChartCard symbol={SYMBOL} context={meta} />) {
  const container = new MiniEl("div");
  const root = createRoot(container as unknown as Element);
  act(() => { root.render(<QueryClientProvider client={client}>{node}</QueryClientProvider>); });
  return {
    container,
    unmount: () => { act(() => { root.unmount(); }); },
  };
}

describe("PGC-S66C R1: useChanSync 真实 React 19 生命周期与竞态回归 (P1-03 ~ P1-07)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
    (globalThis as Record<string, unknown>).React = React;
    doc = {
      nodeType: 9,
      activeElement: null,
      createElement: (tag: string) => new MiniEl(tag),
      createTextNode: (t: string) => { const n = new MiniNode(3); n.nodeValue = String(t); return n; },
      createComment: (t: string) => { const n = new MiniNode(8); n.nodeValue = String(t); return n; },
      documentElement: new MiniEl("html"),
      body: new MiniEl("body"),
      defaultView: null as unknown,
      addEventListener: () => {},
      removeEventListener: () => {},
    };
    const win = {
      document: doc,
      setTimeout,
      clearTimeout,
      requestAnimationFrame: (cb: () => void) => setTimeout(cb, 16),
      cancelAnimationFrame: (id: number) => clearTimeout(id),
      matchMedia: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
      getComputedStyle: () => ({ getPropertyValue: () => "" }),
      addEventListener: () => {},
      removeEventListener: () => {},
      devicePixelRatio: 1,
      HTMLIFrameElement: class {},
      HTMLElement: MiniEl,
      Node: MiniNode,
    };
    doc.defaultView = win;
    vi.stubGlobal("window", win);
    vi.stubGlobal("document", doc);
    vi.stubGlobal("HTMLElement", MiniEl);
    vi.stubGlobal("HTMLIFrameElement", win.HTMLIFrameElement);
    vi.stubGlobal("Element", MiniEl);
    vi.stubGlobal("Node", MiniNode);
    vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
    useTerminalStore.setState({ ...useTerminalStore.getInitialState(), pushToast: vi.fn() });
    useAuthStore.getState().setAuth(user, "tok");
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(chanKey, makeChan(D3, 10));
    client.setQueryData(klineKey, makeKline(D3, 11));
  });

  afterEach(async () => {
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    client.clear();
    useAuthStore.getState().clearAuth();
    useTerminalStore.setState(useTerminalStore.getInitialState());
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("P1-03: 强刷途中普通读提交新交易日或更新价后，旧强刷不得退日覆盖，且已删查询不被复建", async () => {
    let resolveC!: (v: ChanOverlayResponse) => void;
    let resolveK!: (v: UniversalKlineResponse) => void;
    vi.spyOn(api, "getChanOverlay").mockImplementation(() => new Promise((r) => { resolveC = r; }));
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveK = r; }));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      // Normal read commits newer 2026-12-10 before older force refresh returns 2026-12-09.
      act(() => { client.setQueryData(klineKey, makeKline(D4, 13)); });
      await act(async () => {
        resolveK(makeKline(D3, 11));
        resolveC(makeChan(D3, 11));
        await Promise.resolve();
      });
      expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date).toBe("2026-12-10");
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(10);
    } finally {
      mounted.unmount();
    }

    // Removed query must NOT be recreated as a 0-observer entry.
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(chanKey, makeChan(D3, 10));
    client.setQueryData(klineKey, makeKline(D3, 11));
    let resolveC2!: (v: ChanOverlayResponse) => void;
    vi.spyOn(api, "getChanOverlay").mockImplementation(() => new Promise((r) => { resolveC2 = r; }));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const m2 = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      client.removeQueries({ queryKey: chanKey, exact: true });
      await act(async () => { resolveC2(makeChan(D3, 11)); await Promise.resolve(); });
      expect(client.getQueryCache().find({ queryKey: chanKey, exact: true })).toBeUndefined();
    } finally {
      m2.unmount();
    }
  });

  it.each(["C-first", "K-first"] as const)("P1-04: 两侧返回新交易日 12-10 时 %s 顺序均原子提交双方并对齐", async (order) => {
    let resolveC!: (v: ChanOverlayResponse) => void;
    let resolveK!: (v: UniversalKlineResponse) => void;
    const signals: Array<AbortSignal | undefined> = [];
    vi.spyOn(api, "getChanOverlay").mockImplementation((_s, _p, _r, _a, _ao, _rf, sig) => {
      signals.push(sig);
      return new Promise((r) => { resolveC = r; });
    });
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveK = r; }));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      if (order === "C-first") {
        await act(async () => { resolveC(makeChan(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
        await act(async () => { resolveK(makeKline(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
      } else {
        await act(async () => { resolveK(makeKline(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
        await act(async () => { resolveC(makeChan(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
      }
      expect(signals[0]?.aborted).toBe(false);
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_trade_date).toBe("2026-12-10");
      expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date).toBe("2026-12-10");
      expect(mounted.container.textContent).toContain("ok");
    } finally {
      mounted.unmount();
    }
  });

  it("P1-05: 拒收单根截断、缺 adj_applied、offline 覆盖 live 与四摘要全缺的坏包并保留重试入口", async () => {
    const cases: Array<() => void> = [
      () => {
        vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("fail"));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(["2026-12-09"], 12));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("fail"));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 12, { adj_applied: undefined }));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 11, { data_origin: "offline" }));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockResolvedValue(
          makeChan(D3, 11, { latest_bar_high: undefined, latest_bar_low: undefined, latest_bar_close: undefined, visible_price_digest: undefined })
        );
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
      },
    ];
    for (const setup of cases) {
      client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      client.setQueryData(chanKey, makeChan(D3, 10));
      client.setQueryData(klineKey, makeKline(D3, 11));
      vi.restoreAllMocks();
      setup();
      const mounted = mountMini();
      try {
        await act(async () => { await vi.advanceTimersByTimeAsync(7500); });
        expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(10);
        expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.bars.length).toBe(3);
        expect(mounted.container.findButton("重试")).toBeTruthy();
      } finally {
        mounted.unmount();
      }
    }
  });

  it("P1-06: 真实 React 挂载下手动重试单击/同步双击不自中止 signal、异步回包成功对齐且不触发 500ms 自动续排", async () => {
    const signals: Array<AbortSignal | undefined> = [];
    let resolveManualC!: (v: ChanOverlayResponse) => void;
    const chanSpy = vi.spyOn(api, "getChanOverlay")
      .mockRejectedValueOnce(new ApiError("刷新过于频繁，请在 3 秒后重试", 429, 3))
      .mockImplementationOnce((_s, _p, _r, _a, _ao, _rf, sig) => {
        signals.push(sig);
        return new Promise((r) => { resolveManualC = r; });
      });
    const klineSpy = vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      expect(mounted.container.findButton("重试")).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
      const btn = mounted.container.findButton("重试");
      expect(btn).toBeTruthy();
      // Synchronous double click must send exactly one manual request and must NOT abort its own signal.
      act(() => { clickButton(btn!); clickButton(btn!); });
      expect(chanSpy).toHaveBeenCalledTimes(2);
      expect(klineSpy).toHaveBeenCalledTimes(2);
      expect(signals[0]?.aborted).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(100);
        resolveManualC(makeChan(D3, 11));
        await Promise.resolve();
      });
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(11);
      await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
      expect(chanSpy).toHaveBeenCalledTimes(2); // Zero spurious 500ms auto-retry!
    } finally {
      mounted.unmount();
    }
  });

  it("P1-07: 429 即时跨小图共享且不等慢 K，错开挂载与 live 复权拒收均严守 5s 冷却", async () => {
    // 1. C gets 429 (3s) at 500ms while K hangs until 4000ms -> 2nd mini mounted at 600ms must NOT hit at 1100ms.
    let resolveSlowK!: (v: UniversalKlineResponse) => void;
    const chanSpy = vi.spyOn(api, "getChanOverlay").mockRejectedValue(new ApiError("刷新过于频繁，请在 3 秒后重试", 429));
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveSlowK = r; }));
    const m1 = mountMini();
    let m2: ReturnType<typeof mountMini> | null = null;
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      expect(chanSpy).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(100); });
      m2 = mountMini();
      await act(async () => { await vi.advanceTimersByTimeAsync(600); }); // t=1200ms (past m2's 500ms)
      expect(chanSpy).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(2300); }); // t=3500ms -> 3s elapsed from t=500!
      expect(m1.container.findButton("重试")).toBeTruthy();
      expect(m2.container.findButton("重试")).toBeTruthy();
      resolveSlowK(makeKline(D3, 11));
    } finally {
      m2?.unmount();
      m1.unmount();
    }

    // 2. Live response rejected locally for adj_applied mismatch still enforces 5s server cooldown.
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(chanKey, makeChan(D3, 10));
    client.setQueryData(klineKey, makeKline(D3, 11));
    vi.restoreAllMocks();
    const chanSpy2 = vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 11, { adj_applied: true }));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const m3 = mountMini();
    let m4: ReturnType<typeof mountMini> | null = null;
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(200); });
      m4 = mountMini(); // staggered 200ms
      await act(async () => { await vi.advanceTimersByTimeAsync(300); }); // t=500
      expect(chanSpy2).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(1500); }); // t=2000 (past 700 & 1700!)
      expect(chanSpy2).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(3600); }); // t=5600 (past 5500)
      expect(chanSpy2).toHaveBeenCalledTimes(2);
    } finally {
      m4?.unmount();
      m3.unmount();
    }
  });
});
