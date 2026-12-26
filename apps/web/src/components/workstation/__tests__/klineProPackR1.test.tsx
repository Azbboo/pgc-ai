import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { view } from "@/components/advisor/__tests__/advisorFixtures";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { IChartApi } from "lightweight-charts";
import type { UniversalKlineBar } from "@/types/terminal";
import { computeVisibleVpvr } from "../vpvrCalc";
import { paintChartOverlay } from "../chartOverlay";
import { ChartTools } from "../ChartControls";
import { ToolPopover } from "../ChartToolPopover";

// Minimal deterministic React hook runtime for testing useRangeMeasure in Vitest node env
type EffectRec = { deps?: readonly unknown[]; cleanup?: void | (() => void); fn: () => void | (() => void) };
const hookEnv = vi.hoisted(() => ({
  active: false,
  idx: 0,
  slots: [] as unknown[],
  effects: [] as Array<EffectRec | undefined>,
  pending: [] as number[],
  rerender: () => {},
}));

vi.mock("react", async (load) => {
  const real = await load<typeof import("react")>();
  const depsChanged = (prev?: readonly unknown[], next?: readonly unknown[]) =>
    !prev || !next || prev.length !== next.length || next.some((v, i) => !Object.is(v, prev[i]));
  return {
    ...real,
    useState: (init: unknown) => {
      if (!hookEnv.active) return real.useState(init);
      const slot = hookEnv.idx++;
      if (!(slot in hookEnv.slots)) hookEnv.slots[slot] = typeof init === "function" ? (init as () => unknown)() : init;
      const set = (next: unknown) => {
        const val = typeof next === "function" ? (next as (prev: unknown) => unknown)(hookEnv.slots[slot]) : next;
        if (!Object.is(val, hookEnv.slots[slot])) {
          hookEnv.slots[slot] = val;
          hookEnv.rerender();
        }
      };
      return [hookEnv.slots[slot], set];
    },
    useRef: (init: unknown) => {
      if (!hookEnv.active) return real.useRef(init);
      const slot = hookEnv.idx++;
      if (!(slot in hookEnv.slots)) hookEnv.slots[slot] = { current: init };
      return hookEnv.slots[slot];
    },
    useMemo: (fn: () => unknown, deps?: readonly unknown[]) => {
      if (!hookEnv.active) return real.useMemo(fn, deps as React.DependencyList);
      const slot = hookEnv.idx++;
      const prev = hookEnv.slots[slot] as { val: unknown; deps?: readonly unknown[] } | undefined;
      if (!prev || depsChanged(prev.deps, deps)) hookEnv.slots[slot] = { val: fn(), deps };
      return (hookEnv.slots[slot] as { val: unknown }).val;
    },
    useCallback: (fn: unknown, deps?: readonly unknown[]) => {
      if (!hookEnv.active) return real.useCallback(fn as never, deps as never);
      const slot = hookEnv.idx++;
      const prev = hookEnv.slots[slot] as { val: unknown; deps?: readonly unknown[] } | undefined;
      if (!prev || depsChanged(prev.deps, deps)) hookEnv.slots[slot] = { val: fn, deps };
      return (hookEnv.slots[slot] as { val: unknown }).val;
    },
    useEffect: (fn: () => void | (() => void), deps?: readonly unknown[]) => {
      if (!hookEnv.active) return real.useEffect(fn, deps);
      const slot = hookEnv.idx++;
      const prev = hookEnv.effects[slot];
      if (!prev || depsChanged(prev.deps, deps)) {
        hookEnv.effects[slot] = { deps, cleanup: prev?.cleanup, fn };
        hookEnv.pending.push(slot);
      }
    },
  };
});

import { useRangeMeasure } from "../useRangeMeasure";

function build90Bars(): UniversalKlineBar[] {
  const dates: string[] = [];
  const d = new Date("2026-12-25T00:00:00Z");
  while (dates.length < 90) {
    const wd = d.getUTCDay();
    if (wd !== 0 && wd !== 6) dates.push(d.toISOString().slice(0, 10));
    d.setUTCDate(d.getUTCDate() - 1);
  }
  dates.reverse();

  const closes: number[] = [];
  for (let i = 0; i < 35; i++) closes.push(Number((13.6 + 0.65 * Math.sin(i * 0.42) + (i % 4) * 0.12).toFixed(2)));
  let p = 14.4;
  for (let i = 0; i < 17; i++) { p += 0.55 + (i % 3) * 0.16; closes.push(Number(p.toFixed(2))); }
  for (let i = 0; i < 17; i++) { p -= 0.48 + (i % 3) * 0.08; closes.push(Number(p.toFixed(2))); }
  for (let i = 0; i < 13; i++) { p += 0.36 + (i % 2) * 0.12; closes.push(Number(p.toFixed(2))); }
  closes.push(22.95, 22.65, 22.4, 22.05, 21.85, 21.6, 21.5, 21.35);

  return closes.map((c, i) => {
    const prev = i > 0 ? closes[i - 1] : Number((c * 0.99).toFixed(2));
    const o = Number(((prev + c) / 2 + (c >= prev ? 0.12 : -0.12)).toFixed(2));
    const h = Number((Math.max(o, c) + 0.35 + (i % 3) * 0.12).toFixed(2));
    const l = Number((Math.min(o, c) - 0.32 - (i % 2) * 0.1).toFixed(2));
    const turnoverYi =
      i >= 44 && i <= 57 ? Number((58 + (i % 5) * 4.2).toFixed(2)) :
      i >= 10 && i <= 25 ? Number((34 + (i % 4) * 3.1).toFixed(2)) :
      i >= 72 && i <= 82 ? Number((38 + (i % 3) * 3.8).toFixed(2)) :
      Number((16 + (i % 5) * 2.4).toFixed(2));
    return {
      iso: dates[i], o, h, l, c, prev, pctChg: 0, turnoverYi, turnoverKnown: true, hasTrades: true,
      vMult: 1, ma5: c, ma10: c, ma20: c, ma60: c, bollU: c * 1.05, bollL: c * 0.95, dif: 0, dea: 0, macd: 0,
    };
  });
}

function makeFakeTarget() {
  const listeners = new Map<string, Set<(e: Record<string, unknown>) => void>>();
  let capturedId: number | null = null;
  const target = {
    addEventListener: vi.fn((type: string, fn: (e: Record<string, unknown>) => void) => {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type)!.add(fn);
    }),
    removeEventListener: vi.fn((type: string, fn: (e: Record<string, unknown>) => void) => {
      listeners.get(type)?.delete(fn);
    }),
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 700, height: 420 }),
    setPointerCapture: vi.fn((id: number) => { capturedId = id; }),
    hasPointerCapture: vi.fn((id: number) => capturedId === id),
    releasePointerCapture: vi.fn((id: number) => { if (capturedId === id) capturedId = null; }),
    dispatch(type: string, event: Record<string, unknown>) {
      for (const fn of Array.from(listeners.get(type) ?? [])) fn(event);
    },
    isCaptured: () => capturedId !== null,
  };
  return target;
}

function mountMeasureHarness(initialProps: Parameters<typeof useRangeMeasure>[0]) {
  hookEnv.active = true;
  hookEnv.slots = [];
  hookEnv.effects = [];
  hookEnv.pending = [];
  let props = initialProps;
  let latest!: ReturnType<typeof useRangeMeasure>;

  const flush = () => {
    const queue = hookEnv.pending.splice(0);
    for (const slot of queue) {
      const rec = hookEnv.effects[slot];
      if (!rec) continue;
      rec.cleanup?.();
      rec.cleanup = rec.fn();
    }
  };
  const RenderHarness = () => {
    hookEnv.idx = 0;
    latest = useRangeMeasure(props);
    flush();
  };
  hookEnv.rerender = RenderHarness;
  RenderHarness();

  return {
    get current() { return latest; },
    update(patch: Partial<Parameters<typeof useRangeMeasure>[0]>) {
      props = { ...props, ...patch };
      RenderHarness();
    },
    unmount() {
      for (const rec of hookEnv.effects) rec?.cleanup?.();
      hookEnv.active = false;
    },
  };
}

const initialDesk = useTerminalStore.getState();

afterEach(() => {
  hookEnv.active = false;
  useTerminalStore.setState(initialDesk);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("R1 P1-1 & P1-2 & P1-7 · VPVR 严格可见末收 + 混合未知等权 + POC 右轴槽", () => {
  it("P1-1: 历史可见窗口 45–87 严格按第 87 根收盘 21.60 计算获利盘 (~34.6%)，不泄露第 89 根未来价 21.35", () => {
    const bars = build90Bars();
    expect(bars[87].c).toBe(21.6);
    expect(bars[89].c).toBe(21.35);

    const hist = computeVisibleVpvr(bars, { from: 45, to: 87 }, 21.35, 32)!;
    expect(hist.referencePrice).toBe(21.6);
    expect(hist.isHistoricalWindow).toBe(true);
    expect(hist.profitRatioPct).toBeCloseTo(34.6, 1);

    const live = computeVisibleVpvr(bars, { from: 0, to: 89 }, null, 32)!;
    expect(live.referencePrice).toBe(21.35);
    expect(live.isHistoricalWindow).toBe(false);
    expect(live.profitRatioPct).toBeCloseTo(59.2, 1);
  });

  it("P1-2: 可见区间混合已知与未知成交额交易日时降级等权并标注等权，两根各占 50%", () => {
    const b0: UniversalKlineBar = {
      iso: "2026-12-01", o: 10, h: 10, l: 10, c: 10, prev: 10, pctChg: 0,
      turnoverYi: 30, turnoverKnown: true, hasTrades: true,
      vMult: 1, ma5: 10, ma10: 10, ma20: 10, ma60: 10, bollU: 11, bollL: 9, dif: 0, dea: 0, macd: 0,
    };
    const b1: UniversalKlineBar = {
      ...b0, iso: "2026-12-02", o: 11, h: 11, l: 11, c: 11, prev: 10,
      turnoverYi: 0, turnoverKnown: false, hasTrades: true,
    };
    const res = computeVisibleVpvr([b0, b1], { from: 0, to: 1 }, null, 16)!;
    expect(res.weightMode).toBe("equal");
    expect(res.barCount).toBe(2);
    expect(res.totalWeight).toBe(2);
    expect(res.avgCost).toBeCloseTo(10.5, 1);
    const nonZero = res.bins.filter((b) => b.weight > 0);
    expect(nonZero).toHaveLength(2);
    expect(nonZero[0].share).toBeCloseTo(0.5, 6);
    expect(nonZero[1].share).toBeCloseTo(0.5, 6);
  });

  it("P1-1 + P1-2 + P1-7: POC 价签严格绘制在右侧价格轴槽内 (x >= plotW + 2)，且历史窗口标「区间获利」、混合未知标「等权」", () => {
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "JetBrains Mono" }));
    const bars = build90Bars();
    bars[50] = { ...bars[50], turnoverKnown: false, turnoverYi: 0 };

    const texts: Array<{ text: string; x: number; y: number }> = [];
    const pills: Array<{ x: number; y: number; w: number; h: number }> = [];
    const ctx = new Proxy(
      {
        fillText: vi.fn((text: string, x: number, y: number) => texts.push({ text, x, y })),
        roundRect: vi.fn((x: number, y: number, w: number, h: number) => pills.push({ x, y, w, h })),
        measureText: (t: string) => ({ width: t.length * 5.2 }),
      },
      { get: (o, k) => Reflect.get(o, k) ?? vi.fn() }
    ) as unknown as CanvasRenderingContext2D;
    const canvas = { width: 0, height: 0, getContext: () => ctx } as unknown as HTMLCanvasElement;
    const host = { clientWidth: 390, clientHeight: 380, dataset: {} as DOMStringMap } as unknown as HTMLDivElement;

    paintChartOverlay(
      canvas,
      { priceToCoordinate: (p: number) => 240 - (p - 12) * 14 } as unknown as Parameters<typeof paintChartOverlay>[1],
      host,
      {
        priceScale: () => ({ width: () => 56 }),
        timeScale: () => ({ height: () => 26, getVisibleLogicalRange: () => ({ from: 45, to: 87 }) }),
      } as unknown as Parameters<typeof paintChartOverlay>[3],
      null, true, getThemeColors("midnight", "red-up"),
      { showRiskSandbox: false, trigPrice: 0, stopPrice: 0, targetPrice: 0, showChip: true, chipBins: [], bars }
    );

    const plotW = 390 - 56; // 334
    expect(Number(host.dataset.vpvrPlotW)).toBe(plotW);
    expect(Number(host.dataset.vpvrPocTagX)).toBeGreaterThanOrEqual(plotW + 2);
    expect(pills.some((r) => r.x >= plotW + 2 && r.x + r.w <= 390)).toBe(true);
    expect(texts.some((t) => t.x > plotW && /^(POC |¥)\d+\.\d{2}$/.test(t.text))).toBe(true);
    expect(texts.some((t) => t.text.includes("区间获利") && t.text.includes("等权"))).toBe(true);
  });
});

describe("R1 P1-3, P1-4, P1-5, P1-6 · 测距中止/ISO锚定/互斥/防原生触摸平移", () => {
  it("P1-3 + P1-5 + P1-6: 拖拽中 Esc/切股彻底中止且不复活；滑窗刷新 ISO 锚定零漂移；触摸+指针流锁原生平移精准测得 60..82", () => {
    const win = makeFakeTarget();
    vi.stubGlobal("window", win);
    vi.stubGlobal("Element", class FakeElement { closest() { return null; } });
    const host = makeFakeTarget();
    const bars = build90Bars();

    let scrollOpts = { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true };
    let panOffset = 0;
    const applyOptions = vi.fn((patch: { handleScroll?: typeof scrollOpts }) => {
      if (patch.handleScroll) scrollOpts = { ...scrollOpts, ...patch.handleScroll };
    });
    const chart = {
      options: () => ({ handleScroll: scrollOpts }),
      applyOptions,
      timeScale: () => ({
        width: () => 640,
        height: () => 26,
        coordinateToLogical: (x: number) => Math.round(x / 6) + panOffset,
      }),
    } as unknown as IChartApi;

    const onExitMode = vi.fn();
    const h = mountMeasureHarness({
      hostRef: { current: host as unknown as HTMLDivElement },
      chartRef: { current: chart },
      bars,
      period: "day",
      resetKey: "600410.SH|day|1y|true",
      chartKey: "k1",
      measureMode: true,
      disabled: false,
      onExitMode,
    });

    // P1-6: lightweight-charts native mouse/touch scroll locked immediately when measureMode=true
    expect(scrollOpts.horzTouchDrag).toBe(false);
    expect(scrollOpts.pressedMouseMove).toBe(false);

    // P1-6: dual pointer + touch stream from index 60 (x=360) -> index 82 (x=492)
    const mkEvt = (clientX: number, clientY: number) => ({
      isPrimary: true, button: 0, pointerId: 7, clientX, clientY, shiftKey: false, target: null,
      preventDefault: vi.fn(), stopPropagation: vi.fn(),
    });
    const tsDown = {
      touches: [{ identifier: 1, clientX: 360, clientY: 120 }], changedTouches: [],
      target: null, preventDefault: vi.fn(), stopPropagation: vi.fn(),
    };
    const tsMove = {
      touches: [{ identifier: 1, clientX: 492, clientY: 120 }], changedTouches: [],
      target: null, preventDefault: vi.fn(), stopPropagation: vi.fn(),
    };
    host.dispatch("pointerdown", mkEvt(360, 120));
    host.dispatch("touchstart", tsDown);
    if (scrollOpts.horzTouchDrag) panOffset -= 15; // simulates lightweight-charts native pan if unlocked
    host.dispatch("pointermove", mkEvt(492, 120));
    host.dispatch("touchmove", tsMove);
    host.dispatch("pointerup", mkEvt(492, 120));

    expect(tsDown.preventDefault).toHaveBeenCalled();
    expect(tsMove.preventDefault).toHaveBeenCalled();
    expect(panOffset).toBe(0);
    expect(h.current.result).not.toBeNull();
    expect(h.current.result!.startIndex).toBe(60);
    expect(h.current.result!.endIndex).toBe(82);
    expect(h.current.result!.barCount).toBe(23);
    const lockedStartIso = h.current.result!.startIso;
    const lockedEndIso = h.current.result!.endIso;
    const lockedDelta = h.current.result!.deltaPct;

    // P1-5: Sliding window refresh (drop bar 0, append new tail bar) keeps exact ISO & deltaPct
    const shifted = [...bars.slice(1), { ...bars[89], iso: "2026-12-28", c: 22.1 }];
    h.update({ bars: shifted });
    expect(h.current.result!.startIso).toBe(lockedStartIso);
    expect(h.current.result!.endIso).toBe(lockedEndIso);
    expect(h.current.result!.startIndex).toBe(59);
    expect(h.current.result!.endIndex).toBe(81);
    expect(h.current.result!.deltaPct).toBeCloseTo(lockedDelta!, 6);

    // P1-3A: Mid-drag Escape aborts drag, releases pointer capture, and subsequent pointermove never resurrects anchor
    host.dispatch("pointerdown", mkEvt(180, 120)); // idx 30
    host.dispatch("pointermove", mkEvt(240, 120)); // idx 40
    expect(host.isCaptured()).toBe(true);
    expect(h.current.result).not.toBeNull();
    win.dispatch("keydown", { key: "Escape", stopPropagation: vi.fn() });
    expect(host.isCaptured()).toBe(false);
    expect(host.releasePointerCapture).toHaveBeenCalled();
    expect(onExitMode).toHaveBeenCalled();
    expect(h.current.result).toBeNull();
    host.dispatch("pointermove", mkEvt(300, 120));
    expect(h.current.result).toBeNull();

    // P1-3B: Mid-drag stock switch (resetKey change) aborts drag and subsequent pointermove never resurrects anchor
    host.dispatch("pointerdown", mkEvt(180, 120));
    host.dispatch("pointermove", mkEvt(240, 120));
    expect(h.current.result).not.toBeNull();
    h.update({ resetKey: "300502.SZ|day|1y|true" });
    expect(host.isCaptured()).toBe(false);
    expect(h.current.result).toBeNull();
    host.dispatch("pointermove", mkEvt(360, 120));
    expect(h.current.result).toBeNull();

    // Turning off measureMode restores original lightweight-charts handleScroll options
    h.update({ measureMode: false });
    expect(scrollOpts.horzTouchDrag).toBe(true);
    expect(scrollOpts.pressedMouseMove).toBe(true);
    h.unmount();
  });

  it("P1-4: 不复权下先开测距再点画低吸线时严格退出测距并激活 pickMode，不锁死按钮", () => {
    useTerminalStore.setState({ klineAdjustMode: "none", pickMode: null });
    let measuring = true;
    const toggleMeasure = vi.fn(() => { measuring = !measuring; });

    // Render ChartTools and open the 画线 popover children to invoke 低吸线
    view(
      <ChartTools
        tacticalActive={false}
        ruler={false}
        toggleRuler={vi.fn()}
        measuring={measuring}
        toggleMeasure={toggleMeasure}
      />
    );
    const drawPopoverCall = vi.mocked(React.createElement).mock.calls.find(
      ([type, props]) => type === ToolPopover && (props as Record<string, unknown>)?.label === "画线"
    );
    expect(drawPopoverCall).toBeDefined();
    const renderItems = (
      drawPopoverCall![2] ?? (drawPopoverCall![1] as { children?: unknown }).children
    ) as (close: () => void) => React.ReactNode;
    function DrawMenu() {
      return <>{renderItems(vi.fn())}</>;
    }
    const menu = view(<DrawMenu />);
    menu.click("低吸线");

    expect(toggleMeasure).toHaveBeenCalledOnce();
    expect(measuring).toBe(false);
    expect(useTerminalStore.getState().pickMode).toBe("trig");
  });
});
