import React, { act, useLayoutEffect } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useDismissCollapse } from "@/lib/useMotionGuard";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineBar } from "@/types/terminal";
import type { TacticalLayerData } from "@/components/workstation/useTacticalChart";
import type { Fill } from "@/components/trade/journal";

// Mock FillsDialog & heavy chart sub-overlays so TradingLayer runs real Records state & effects cleanly in Node.
const fillsSpy = vi.fn();
vi.mock("@/components/workstation/FillsDialog", () => ({
  FillsDialog: (props: { open: boolean; day: string; fills: Fill[] }) => {
    fillsSpy({ open: props.open, day: props.day, count: props.fills.length });
    return null;
  },
}));
vi.mock("@/components/workstation/useTacticalAlerts", () => ({
  useTacticalAlerts: () => ({ busy: false, create: vi.fn(), update: vi.fn(), remove: vi.fn() }),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));

// Mock @radix-ui/react-dialog to keep Content mounted while open=false (simulating the 135ms exit Presence window).
const dialogCtx = React.createContext<{ open: boolean; onOpenChange?: (v: boolean) => void }>({ open: false });
vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ open, onOpenChange, children }: { open?: boolean; onOpenChange?: (v: boolean) => void; children: React.ReactNode }) => (
    <dialogCtx.Provider value={{ open: Boolean(open), onOpenChange }}>{children}</dialogCtx.Provider>
  ),
  Trigger: ({ children, asChild, ...rest }: { children: React.ReactNode; asChild?: boolean } & Record<string, unknown>) => {
    const ctx = React.useContext(dialogCtx);
    if (asChild && React.isValidElement(children)) {
      return React.cloneElement(children as React.ReactElement<{ onClick?: () => void }>, { onClick: () => ctx.onOpenChange?.(true) });
    }
    return <button type="button" {...rest} onClick={() => ctx.onOpenChange?.(true)}>{children}</button>;
  },
  Portal: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  Overlay: (props: Record<string, unknown>) => <div data-testid="overlay" {...props} />,
  Content: ({ children, ...props }: { children: React.ReactNode } & Record<string, unknown>) => (
    <div data-testid="dialog-content" {...props}>{children}</div>
  ),
  Title: ({ children, ...props }: { children: React.ReactNode } & Record<string, unknown>) => <h2 {...props}>{children}</h2>,
  Description: ({ children, ...props }: { children: React.ReactNode } & Record<string, unknown>) => <p {...props}>{children}</p>,
  Close: ({ children, ...props }: { children: React.ReactNode } & Record<string, unknown>) => <button type="button" {...props}>{children}</button>,
}));

import { TradingLayer } from "@/components/workstation/TradingLayer";
import { StrategyReport } from "@/components/screener/StrategyReport";
import { SectorDossier } from "@/components/theme/SectorDossier";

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
  style: Record<string, string> = {};
  inert = false;
  clientWidth = 600;
  clientHeight = 320;
  constructor(tag: string) { super(1); this.tagName = tag.toUpperCase(); }
  appendChild(c: MiniNode) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c; }
  insertBefore(c: MiniNode, b: MiniNode | null) {
    if (!b) return this.appendChild(c);
    if (c.parentNode) c.parentNode.removeChild(c);
    const idx = this.childNodes.indexOf(b);
    c.parentNode = this;
    if (idx < 0) this.childNodes.push(c); else this.childNodes.splice(idx, 0, c);
    return c;
  }
  removeChild(c: MiniNode) { const i = this.childNodes.indexOf(c); if (i >= 0) this.childNodes.splice(i, 1); c.parentNode = null; return c; }
  setAttribute(k: string, v: string) { this.attrs[k] = String(v); if (k === "inert") this.inert = true; }
  removeAttribute(k: string) { delete this.attrs[k]; if (k === "inert") this.inert = false; }
  getAttribute(k: string) { return this.attrs[k] ?? null; }
  addEventListener() {}
  removeEventListener() {}
  find(pred: (el: MiniEl) => boolean): MiniEl | null {
    if (pred(this)) return this;
    for (const c of this.childNodes) {
      if (c instanceof MiniEl) { const hit = c.find(pred); if (hit) return hit; }
    }
    return null;
  }
}

let doc: Record<string, unknown>;
let rafQueue: Array<() => void> = [];

function reactProps(el: MiniEl): Record<string, (...args: unknown[]) => unknown> {
  const k = Object.keys(el).find((key) => key.startsWith("__reactProps$"));
  return k ? ((el as unknown as Record<string, Record<string, (...args: unknown[]) => unknown>>)[k] ?? {}) : {};
}

function makeBar(iso: string, c = 100): UniversalKlineBar {
  return {
    iso, o: c, h: c + 2, l: c - 2, c, pctChg: 1, v: 1000, turnoverYi: 5,
    turnoverKnown: true, prev: c - 1, ma5: c, ma10: c, ma20: c, ma60: c, dif: 0, dea: 0, macd: 0, vMult: 1,
  } as unknown as UniversalKlineBar;
}

function makeFill(day: string, seq = 1): Fill {
  return {
    seq, symbol: "600410.SH", name: "样本股", side: "BUY", qty: 100, price: 100,
    fee: 5, at: `${day}T10:00:00+08:00`, note: "", account: "actual",
  } as unknown as Fill;
}

function makeRecords(journalState: { isPending: boolean; isError?: boolean; fills?: Fill[] }): TacticalLayerData {
  return {
    owner: "u1",
    stockName: "样本股",
    drafting: false,
    plans: { data: undefined, isPending: false, isError: false } as unknown as TacticalLayerData["plans"],
    journal: {
      data: journalState.fills !== undefined ? { fills: journalState.fills } : undefined,
      isPending: journalState.isPending,
      isError: Boolean(journalState.isError),
    } as unknown as TacticalLayerData["journal"],
    chosen: undefined,
    candidates: [],
    expired: false,
    linked: undefined,
    source: undefined,
    pool: undefined,
    cost: undefined,
  };
}

describe("PGC-S68A R2 state machines (R0-01 / R0-02 / R0-03)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    rafQueue = [];
    fillsSpy.mockClear();
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.stubGlobal("React", React);
    doc = {
      nodeType: 9,
      activeElement: null,
      createElement: (tag: string) => new MiniEl(tag),
      createElementNS: (_ns: string, tag: string) => new MiniEl(tag),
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
      requestAnimationFrame: (cb: () => void) => { rafQueue.push(cb); return rafQueue.length; },
      cancelAnimationFrame: () => {},
      matchMedia: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
      addEventListener: () => {},
      removeEventListener: () => {},
      HTMLElement: MiniEl,
      HTMLIFrameElement: class {},
      Node: MiniNode,
    };
    doc.defaultView = win;
    vi.stubGlobal("window", win);
    vi.stubGlobal("document", doc);
    vi.stubGlobal("HTMLElement", MiniEl);
    vi.stubGlobal("Element", MiniEl);
    vi.stubGlobal("Node", MiniNode);
    vi.stubGlobal("requestAnimationFrame", win.requestAnimationFrame);
    vi.stubGlobal("cancelAnimationFrame", win.cancelAnimationFrame);
    useTerminalStore.setState({
      ...useTerminalStore.getInitialState(),
      activeSymbol: "600410.SH",
      klineAdjustMode: "none",
      klinePeriod: "day",
      privacyMode: false,
      hideSymbols: false,
      hideResearch: false,
      pushToast: vi.fn(),
    });
    useAuthStore.getState().setAuth({ user_id: "u1", display_name: "测试", username: "t1", role: "trader" }, "tok");
  });

  afterEach(async () => {
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    vi.clearAllTimers();
    useAuthStore.getState().clearAuth();
    useTerminalStore.setState(useTerminalStore.getInitialState());
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("R0-02: cold fill locate waits for pending journal, opens once ready, closes on revoke, and never resurrects", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const day = "2026-12-28";
    const bars = [makeBar(day, 100)];
    const mount = (records: TacticalLayerData, root: ReturnType<typeof createRoot>) => {
      act(() => {
        root.render(
          <QueryClientProvider client={qc}>
            <TradingLayer
              candle={{ current: null }} chart={{ current: null }} refresh={{ current: null }} host={{ current: null }}
              symbol="600410.SH" bars={bars} livePrice={100} records={records}
            />
          </QueryClientProvider>
        );
      });
    };

    // Cold path: bars ready first, journal still pending/undefined
    useTerminalStore.getState().setChartPlan(`fill:${day}:600410.SH`);
    const container = new MiniEl("div");
    const root = createRoot(container as unknown as Element);
    try {
      mount(makeRecords({ isPending: true }), root);
      act(() => { const q = rafQueue.splice(0); q.forEach((fn) => fn()); });
      expect(fillsSpy).toHaveBeenCalledTimes(0);

      // Journal arrives with 1 fill -> pendingLocate resolves and opens FillsDialog
      mount(makeRecords({ isPending: false, fills: [makeFill(day, 101)] }), root);
      expect(fillsSpy.mock.lastCall?.[0]).toEqual({ open: true, day, count: 1 });

      // Revoke last fill -> immediately closes FillsDialog
      mount(makeRecords({ isPending: false, fills: [] }), root);
      expect(fillsSpy.mock.lastCall?.[0]).toEqual({ open: false, day: "", count: 0 });

      // Restoring the fill later MUST NOT resurrect the closed dialog
      mount(makeRecords({ isPending: false, fills: [makeFill(day, 101)] }), root);
      expect(fillsSpy.mock.lastCall?.[0]).toEqual({ open: false, day: "", count: 0 });
    } finally {
      act(() => { root.unmount(); });
    }

    // Warm control: journal already ready before locate
    fillsSpy.mockClear();
    useTerminalStore.getState().setChartPlan(`fill:${day}:600410.SH`);
    const c2 = new MiniEl("div");
    const r2 = createRoot(c2 as unknown as Element);
    try {
      mount(makeRecords({ isPending: false, fills: [makeFill(day, 102)] }), r2);
      act(() => { const q = rafQueue.splice(0); q.forEach((fn) => fn()); });
      expect(fillsSpy.mock.lastCall?.[0]).toEqual({ open: true, day, count: 1 });
      mount(makeRecords({ isPending: false, fills: [] }), r2);
      expect(fillsSpy.mock.lastCall?.[0]).toEqual({ open: false, day: "", count: 0 });
    } finally {
      act(() => { r2.unmount(); });
      qc.clear();
    }
  });

  it("R0-03: useDismissCollapse with real QueryClient structural sharing passes all 7 Codex R1 commit-order cases", async () => {
    type Pick = { id: string; bucket: string };
    type Bundle = { market_gate: { temp: number; decision: string }; picks: Pick[] };
    const KEY = ["warroom-briefing"] as const;

    const runScenario = async (fn: (ctx: {
      qc: QueryClient;
      setFilter: (f: string) => void;
      setPaused: (p: boolean) => void;
      setFetching: (f: boolean) => void;
      trigger: (id: string, perform: () => Promise<boolean>) => Promise<void>;
      startRaw: (id: string, perform: () => Promise<boolean>) => Promise<void>;
      commits: Array<{ ids: string[]; collapsing: string[]; empty: boolean }>;
    }) => Promise<void>) => {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      qc.setQueryData<Bundle>(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [{ id: "P", bucket: "all" }] });
      const commits: Array<{ ids: string[]; collapsing: string[]; empty: boolean }> = [];
      let filter = "all";
      let paused = false;
      let fetching = false;
      let dismissFn: ((item: Pick, perform: () => Promise<boolean>) => Promise<void>) | null = null;

      function Harness() {
        const q = useQuery<Bundle>({ queryKey: KEY, queryFn: async () => qc.getQueryData<Bundle>(KEY)!, staleTime: Infinity });
        const qState = qc.getQueryState(KEY);
        const all = q.data?.picks ?? [];
        const visible = filter === "all" ? all : all.filter((x) => x.bucket === filter);
        const { displayedItems, collapsingIds, runDismiss } = useDismissCollapse({
          allItems: all,
          visibleItems: visible,
          getId: (x) => x.id,
          displayContext: `u1/2026-12-28/${filter}`,
          motionPaused: paused,
          refreshEpoch: (qState?.dataUpdateCount ?? 0) + (qState?.errorUpdateCount ?? 0) + (q.dataUpdatedAt ? 0 : 0),
          refreshFetching: fetching,
          collapseMs: 190,
        });
        dismissFn = runDismiss;
        useLayoutEffect(() => {
          commits.push({
            ids: displayedItems.map((x) => x.id),
            collapsing: Array.from(collapsingIds),
            empty: displayedItems.length === 0,
          });
        });
        return <div>{displayedItems.map((x) => <span key={x.id}>{x.id}</span>)}</div>;
      }

      const container = new MiniEl("div");
      const root = createRoot(container as unknown as Element);
      const rerender = () => act(() => { root.render(<QueryClientProvider client={qc}><Harness /></QueryClientProvider>); });
      rerender();
      await fn({
        qc,
        setFilter: (f) => { filter = f; rerender(); },
        setPaused: (p) => { paused = p; rerender(); },
        setFetching: (f) => { fetching = f; rerender(); },
        trigger: async (id, perform) => {
          await act(async () => { await dismissFn!({ id, bucket: "all" }, perform); });
        },
        startRaw: (id, perform) => dismissFn!({ id, bucket: "all" }, perform),
        commits,
      });
      act(() => { root.unmount(); });
      qc.clear();
    };

    // Case 1: immediate removal after success -> collapses once, then clears
    await runScenario(async ({ qc, trigger, commits }) => {
      await trigger("P", async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] });
        return true;
      });
      expect(commits.some((c) => c.collapsing.includes("P"))).toBe(true);
      await act(async () => { await vi.advanceTimersByTimeAsync(220); });
      expect(commits.at(-1)).toEqual({ ids: [], collapsing: [], empty: true });
    });

    // Case 2: success + same-round refresh STILL has P with UNCHANGED gate (structural sharing) -> later independent removal = 0 collapses
    await runScenario(async ({ qc, setFetching, trigger, commits }) => {
      commits.length = 0;
      await trigger("P", async () => {
        setFetching(true);
        return true;
      });
      // Same-round GET finishes with unchanged market_gate JSON and P still present
      await act(async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [{ id: "P", bucket: "all" }] });
      });
      setFetching(false);
      await act(async () => { await vi.advanceTimersByTimeAsync(75); });
      // Independent refresh removes P -> MUST NOT collapse
      await act(async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] });
      });
      expect(commits.some((c) => c.collapsing.includes("P"))).toBe(false);
    });

    // Case 3: success + changed gate keeps P -> later removal = 0 collapses
    await runScenario(async ({ qc, setFetching, trigger, commits }) => {
      commits.length = 0;
      await trigger("P", async () => { setFetching(true); return true; });
      await act(async () => { qc.setQueryData(KEY, { market_gate: { temp: 61, decision: "hold" }, picks: [{ id: "P", bucket: "all" }] }); });
      setFetching(false);
      await act(async () => { await vi.advanceTimersByTimeAsync(75); });
      await act(async () => { qc.setQueryData(KEY, { market_gate: { temp: 61, decision: "hold" }, picks: [] }); });
      expect(commits.some((c) => c.collapsing.includes("P"))).toBe(false);
    });

    // Case 4: slow 530ms GET finally removes P -> MUST still collapse once (no 450ms premature cutoff)
    await runScenario(async ({ qc, setFetching, trigger, commits }) => {
      commits.length = 0;
      await trigger("P", async () => { setFetching(true); return true; });
      await act(async () => { await vi.advanceTimersByTimeAsync(530); });
      await act(async () => { qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] }); });
      setFetching(false);
      expect(commits.some((c) => c.collapsing.includes("P"))).toBe(true);
      await act(async () => { await vi.advanceTimersByTimeAsync(220); });
      expect(commits.at(-1)).toEqual({ ids: [], collapsing: [], empty: true });
    });

    // Case 5: reverse order — list removes last row first (0ms), DISMISS resolves true at 45ms -> ZERO empty-state flicker before collapse
    await runScenario(async ({ qc, startRaw, commits }) => {
      commits.length = 0;
      let resolveDismiss!: (v: boolean) => void;
      const p = new Promise<boolean>((r) => { resolveDismiss = r; });
      let pending!: Promise<void>;
      act(() => { pending = startRaw("P", () => p); });
      await act(async () => { qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] }); });
      await act(async () => { await vi.advanceTimersByTimeAsync(45); });
      await act(async () => { resolveDismiss(true); await pending; });
      const firstCollapseIdx = commits.findIndex((c) => c.collapsing.includes("P"));
      expect(firstCollapseIdx).toBeGreaterThanOrEqual(0);
      expect(commits.slice(0, firstCollapseIdx + 1).some((c) => c.empty)).toBe(false);
      await act(async () => { await vi.advanceTimersByTimeAsync(220); });
      expect(commits.at(-1)).toEqual({ ids: [], collapsing: [], empty: true });
    });

    // Case 6: filter switch mid-exit -> very first commit in new context has ZERO old exiting rows
    await runScenario(async ({ qc, setFilter, trigger, commits }) => {
      await trigger("P", async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] });
        return true;
      });
      expect(commits.at(-1)?.collapsing).toEqual(["P"]);
      const beforeSwitch = commits.length;
      setFilter("other");
      expect(commits[beforeSwitch]).toEqual({ ids: [], collapsing: [], empty: true });
    });

    // Case 7: restore mid-exit recovers immediately; motionPaused mid-exit clears immediately
    await runScenario(async ({ qc, setPaused, trigger, commits }) => {
      await trigger("P", async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] });
        await vi.advanceTimersByTimeAsync(0);
        return true;
      });
      expect(commits.at(-1)?.collapsing).toEqual(["P"]);
      await act(async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [{ id: "P", bucket: "all" }] });
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(commits.at(-1)?.collapsing).toEqual([]);
      await trigger("P", async () => {
        qc.setQueryData(KEY, { market_gate: { temp: 60, decision: "go" }, picks: [] });
        await vi.advanceTimersByTimeAsync(0);
        return true;
      });
      expect(commits.at(-1)?.collapsing).toEqual(["P"]);
      setPaused(true);
      expect(commits.at(-1)?.collapsing).toEqual([]);
    });
  });

  it("R0-01: SectorDossier & StrategyReport set inert and block capture keydown/click/submit when closed while still mounted", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onEvo = vi.fn();
    const strategyContainer = new MiniEl("div");
    const r1 = createRoot(strategyContainer as unknown as Element);
    act(() => {
      r1.render(
        <QueryClientProvider client={qc}>
          <StrategyReport
            active="s1"
            strategies={[{ strategy_id: "s1", name: "主线低吸", stage_name: "发酵", summary: "ok", pick_count: 1, best_stages: ["ferment"], fit_reason: "fit", metrics: {} } as never]}
            onEvolution={onEvo}
          />
        </QueryClientProvider>
      );
    });
    const content1 = strategyContainer.find((el) => el.getAttribute("data-testid") === "dialog-content");
    expect(content1).toBeTruthy();
    expect(content1!.inert).toBe(true);
    const ev = { preventDefault: vi.fn(), stopPropagation: vi.fn() };
    reactProps(content1!).onKeyDownCapture?.(ev);
    reactProps(content1!).onClickCapture?.(ev);
    reactProps(content1!).onSubmitCapture?.(ev);
    expect(ev.preventDefault).toHaveBeenCalledTimes(3);
    expect(ev.stopPropagation).toHaveBeenCalledTimes(3);
    expect(onEvo).toHaveBeenCalledTimes(0);
    act(() => { r1.unmount(); });

    const dossierContainer = new MiniEl("div");
    const r2 = createRoot(dossierContainer as unknown as Element);
    act(() => {
      r2.render(
        <QueryClientProvider client={qc}>
          <SectorDossier row={{ name: "机器人", sector_name: "机器人" } as never} />
        </QueryClientProvider>
      );
    });
    const content2 = dossierContainer.find((el) => el.getAttribute("data-testid") === "dialog-content");
    expect(content2).toBeTruthy();
    expect(content2!.inert).toBe(true);
    const ev2 = { preventDefault: vi.fn(), stopPropagation: vi.fn() };
    reactProps(content2!).onKeyDownCapture?.(ev2);
    reactProps(content2!).onClickCapture?.(ev2);
    reactProps(content2!).onSubmitCapture?.(ev2);
    expect(ev2.preventDefault).toHaveBeenCalledTimes(3);
    expect(ev2.stopPropagation).toHaveBeenCalledTimes(3);
    expect(dossierContainer.textContent).not.toContain("保存复核");
    act(() => { r2.unmount(); });
    qc.clear();
  });
});
