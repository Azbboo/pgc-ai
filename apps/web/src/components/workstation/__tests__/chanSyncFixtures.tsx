import React from "react";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, vi } from "vitest";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { visiblePriceDigest } from "@/lib/chanAnchors";
import type { ChanOverlayResponse } from "@/lib/chanApi";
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
export const SYMBOL = "600410.SH";
export const user = { user_id: "u1", display_name: "甲", username: "alpha", role: "trader" as const };
const meta = { symbol: SYMBOL, period: "day" as const, adjustMode: "qfq" as const, adjApplied: false };
export const chanKey = marketQueryKeys.chanStructure(SYMBOL, "day", "6m", "qfq");
export const klineKey = marketQueryKeys.kline(SYMBOL, "day", "6m", "qfq");

function makeBars(dates: string[], close: number) {
  return dates.map((iso) => ({ iso, o: close, h: close, l: close, c: close, pctChg: 0, vol: 100, turnoverYi: 1, turnoverKnown: true, prev: close, ma5: close, ma10: close, ma20: close, ma60: close, dif: 0, dea: 0, macd: 0, vMult: 1 }));
}
export function makeKline(dates: string[], close: number, patch: Record<string, unknown> = {}): UniversalKlineResponse {
  const bars = makeBars(dates, close);
  return {
    symbol: SYMBOL, period: "day", range: "6m", adjust_mode: "qfq", adj_applied: false,
    data_origin: "live", stale_reason: null, latest_trade_date: dates.at(-1)!, bar_count: bars.length, bars,
    ...patch,
  } as unknown as UniversalKlineResponse;
}
export function makeChan(dates: string[], close: number, patch: Record<string, unknown> = {}): ChanOverlayResponse {
  const bars = makeBars(dates, close);
  return {
    symbol: SYMBOL, name: "样本", industry: "软件", period: "day", range: "6m", adjust_mode: "qfq", adj_applied: false,
    data_origin: "live", stale_reason: null, latest_trade_date: dates.at(-1)!, bar_count: bars.length,
    latest_bar_high: close, latest_bar_low: close, latest_bar_close: close, visible_price_digest: visiblePriceDigest(bars),
    strokes: [], pivots: [], signals: [], fractals: [], divergence_pairs: [], anchors: [], summary_cn: "ok", watch_note_cn: "",
    ...patch,
  } as unknown as ChanOverlayResponse;
}

export const D3 = ["2026-12-07", "2026-12-08", "2026-12-09"];
export const D4 = [...D3, "2026-12-10"];
export let client: QueryClient;

export function clickButton(btn: MiniEl) {
  const propKey = Object.keys(btn).find((k) => k.startsWith("__reactProps$"));
  const props = propKey ? (btn as unknown as Record<string, { onClick?: () => void }>)[propKey] : undefined;
  expect(props?.onClick).toBeTypeOf("function");
  props!.onClick!();
}

export function mountMini(node: React.ReactElement = <ChanMiniChartCard symbol={SYMBOL} context={meta} />) {
  const container = new MiniEl("div");
  const root = createRoot(container as unknown as Element);
  act(() => { root.render(<QueryClientProvider client={client}>{node}</QueryClientProvider>); });
  return {
    container,
    unmount: () => { act(() => { root.unmount(); }); },
  };
}

export function resetClient() {
  client?.clear();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(chanKey, makeChan(D3, 10));
  client.setQueryData(klineKey, makeKline(D3, 11));
}

export function installChanFixture() {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.stubGlobal("React", React);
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
    resetClient();
  });

  afterEach(async () => {
    client.clear();
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    vi.clearAllTimers();
    useAuthStore.getState().clearAuth();
    useTerminalStore.setState(useTerminalStore.getInitialState());
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });
}
