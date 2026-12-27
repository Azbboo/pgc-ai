import type React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getThemeColors } from "@/lib/themeColors";
import type { IChartApi } from "lightweight-charts";
import type { UniversalKlineBar } from "@/types/terminal";
import { paintChartOverlay } from "../chartOverlay";

type EffectRec = { deps?: readonly unknown[]; cleanup?: void | (() => void); fn: () => void | (() => void) };
const hookEnv = vi.hoisted(() => ({
  active: false, idx: 0, slots: [] as unknown[],
  effects: [] as Array<EffectRec | undefined>, pending: [] as number[], rerender: () => {},
}));

vi.mock("react", async (load) => {
  const real = await load<typeof import("react")>();
  const changed = (a?: readonly unknown[], b?: readonly unknown[]) =>
    !a || !b || a.length !== b.length || b.some((v, i) => !Object.is(v, a[i]));
  return {
    ...real,
    useState: (init: unknown) => {
      if (!hookEnv.active) return real.useState(init);
      const slot = hookEnv.idx++;
      if (!(slot in hookEnv.slots)) hookEnv.slots[slot] = typeof init === "function" ? (init as () => unknown)() : init;
      return [hookEnv.slots[slot], (n: unknown) => {
        const val = typeof n === "function" ? (n as (p: unknown) => unknown)(hookEnv.slots[slot]) : n;
        if (!Object.is(val, hookEnv.slots[slot])) { hookEnv.slots[slot] = val; hookEnv.rerender(); }
      }];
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
      if (!prev || changed(prev.deps, deps)) hookEnv.slots[slot] = { val: fn(), deps };
      return (hookEnv.slots[slot] as { val: unknown }).val;
    },
    useCallback: (fn: unknown, deps?: readonly unknown[]) => {
      if (!hookEnv.active) return real.useCallback(fn as never, deps as never);
      const slot = hookEnv.idx++;
      const prev = hookEnv.slots[slot] as { val: unknown; deps?: readonly unknown[] } | undefined;
      if (!prev || changed(prev.deps, deps)) hookEnv.slots[slot] = { val: fn, deps };
      return (hookEnv.slots[slot] as { val: unknown }).val;
    },
    useEffect: (fn: () => void | (() => void), deps?: readonly unknown[]) => {
      if (!hookEnv.active) return real.useEffect(fn, deps);
      const slot = hookEnv.idx++;
      const prev = hookEnv.effects[slot];
      if (!prev || changed(prev.deps, deps)) {
        hookEnv.effects[slot] = { deps, cleanup: prev?.cleanup, fn };
        hookEnv.pending.push(slot);
      }
    },
  };
});

import { markChartDisposed, useRangeMeasure } from "../useRangeMeasure";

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
  return {
    addEventListener: vi.fn((t: string, fn: (e: Record<string, unknown>) => void) => {
      if (!listeners.has(t)) listeners.set(t, new Set());
      listeners.get(t)!.add(fn);
    }),
    removeEventListener: vi.fn((t: string, fn: (e: Record<string, unknown>) => void) => { listeners.get(t)?.delete(fn); }),
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 700, height: 420 }),
    setPointerCapture: vi.fn(), hasPointerCapture: vi.fn(() => false), releasePointerCapture: vi.fn(),
    dispatch(t: string, e: Record<string, unknown>) { for (const fn of Array.from(listeners.get(t) ?? [])) fn(e); },
  };
}

function mountMeasureHarness(initialProps: Parameters<typeof useRangeMeasure>[0]) {
  hookEnv.active = true; hookEnv.slots = []; hookEnv.effects = []; hookEnv.pending = [];
  let props = initialProps;
  let latest!: ReturnType<typeof useRangeMeasure>;
  const flush = () => {
    for (const s of hookEnv.pending.splice(0)) {
      const rec = hookEnv.effects[s];
      if (!rec) continue;
      rec.cleanup?.(); rec.cleanup = rec.fn();
    }
  };
  const RenderHarness = () => { hookEnv.idx = 0; latest = useRangeMeasure(props); flush(); };
  hookEnv.rerender = RenderHarness; RenderHarness();
  return {
    get current() { return latest; },
    update(patch: Partial<Parameters<typeof useRangeMeasure>[0]>) { props = { ...props, ...patch }; RenderHarness(); },
    unmount() { for (const rec of hookEnv.effects) rec?.cleanup?.(); hookEnv.active = false; },
  };
}

afterEach(() => { hookEnv.active = false; vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("R2 P1-1, P1-2, P1-3 · 防 disposed 异常 / 移动端双轻点去重 / POC 防撞现价标签", () => {
  it("R2 P1-1: 测距锁滚动后图表重建或卸载时不向已销毁 chart 调用 applyOptions", () => {
    vi.stubGlobal("window", makeFakeTarget());
    vi.stubGlobal("Element", class { closest() { return null; } });
    const host = makeFakeTarget();
    const makeChart = () => {
      let disposed = false;
      return {
        markRemoved: () => { disposed = true; },
        options: () => ({ handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true } }),
        applyOptions: vi.fn(() => { if (disposed) throw new Error("Object is disposed"); }),
        timeScale: () => ({ width: () => 640, height: () => 26, coordinateToLogical: (x: number) => Math.round(x / 6) }),
      };
    };
    const chartA = makeChart();
    const chartB = makeChart();
    const chartRef = { current: chartA as unknown as IChartApi | null };
    const h = mountMeasureHarness({
      hostRef: { current: host as unknown as HTMLDivElement }, chartRef, bars: build90Bars(),
      period: "day", resetKey: "600410.SH|day", chartKey: "k-ma-on", measureMode: true, disabled: false,
    });
    expect(chartA.applyOptions).toHaveBeenCalledTimes(1);

    markChartDisposed(chartA as unknown as IChartApi);
    chartA.markRemoved();
    chartRef.current = chartB as unknown as IChartApi;
    expect(() => h.update({ chartKey: "k-ma-off" })).not.toThrow();
    expect(chartA.applyOptions).toHaveBeenCalledTimes(1);
    expect(chartB.applyOptions).toHaveBeenCalledTimes(1);

    chartB.markRemoved();
    chartRef.current = null;
    expect(() => h.unmount()).not.toThrow();
    expect(chartB.applyOptions).toHaveBeenCalledTimes(1);
  });

  it("R2 P1-2: 移动端双轻点触发 pointer(touch)+touchstart+兼容mouse 双流时精准完成两点测距且不重置", () => {
    vi.stubGlobal("window", makeFakeTarget());
    vi.stubGlobal("Element", class { closest() { return null; } });
    const host = makeFakeTarget();
    const chart = {
      options: () => ({ handleScroll: { pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: true } }),
      applyOptions: vi.fn(),
      timeScale: () => ({ width: () => 340, height: () => 26, coordinateToLogical: (x: number) => Math.round(x / 6) }),
    } as unknown as IChartApi;
    const h = mountMeasureHarness({
      hostRef: { current: host as unknown as HTMLDivElement }, chartRef: { current: chart },
      bars: build90Bars(), period: "day", resetKey: "600410.SH|day", chartKey: "mob", measureMode: true, disabled: false,
    });

    const fireMobileTap = (x: number, y: number, id: number) => {
      const pt = (pointerType: string) => ({
        isPrimary: true, button: 0, pointerId: id, pointerType, clientX: x, clientY: y,
        shiftKey: false, target: null, preventDefault: vi.fn(), stopPropagation: vi.fn(),
      });
      host.dispatch("pointerdown", pt("touch"));
      host.dispatch("touchstart", { touches: [{ identifier: id, clientX: x, clientY: y }], changedTouches: [], target: null, preventDefault: vi.fn(), stopPropagation: vi.fn() });
      host.dispatch("pointerup", pt("touch"));
      host.dispatch("touchend", { touches: [], changedTouches: [{ identifier: id, clientX: x, clientY: y }], target: null, preventDefault: vi.fn(), stopPropagation: vi.fn() });
      host.dispatch("pointerdown", pt("mouse"));
      host.dispatch("pointerup", pt("mouse"));
    };

    fireMobileTap(90, 120, 1);
    expect(h.current.result).toBeNull();
    expect(h.current.anchorIso).toBe(build90Bars()[15].iso);

    fireMobileTap(282, 120, 2);
    expect(h.current.result).not.toBeNull();
    expect(h.current.result!.startIndex).toBe(15);
    expect(h.current.result!.endIndex).toBe(47);
    expect(h.current.result!.barCount).toBe(33);
    h.unmount();
  });

  it.each([21.35, 21.79, 21.76])("R2 P1-3: close=%s 与 POC=21.76 贴近时右侧轴 POC 价签与现价标签严格零交集", (closePrice) => {
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "JetBrains Mono" }));
    const bars = build90Bars();
    bars[89] = { ...bars[89], c: closePrice, h: Math.max(bars[89].h, closePrice), l: Math.min(bars[89].l, closePrice) };
    const ctx = new Proxy({ measureText: (t: string) => ({ width: t.length * 5.2 }) }, { get: (o, k) => Reflect.get(o, k) ?? vi.fn() }) as unknown as CanvasRenderingContext2D;
    const host = { clientWidth: 390, clientHeight: 380, dataset: {} as DOMStringMap } as unknown as HTMLDivElement;

    paintChartOverlay(
      { width: 0, height: 0, getContext: () => ctx } as unknown as HTMLCanvasElement,
      { priceToCoordinate: (p: number) => 240 - (p - 16) * 18 } as unknown as Parameters<typeof paintChartOverlay>[1],
      host,
      { priceScale: () => ({ width: () => 56 }), timeScale: () => ({ height: () => 26, getVisibleLogicalRange: () => ({ from: 48, to: 89 }) }) } as unknown as Parameters<typeof paintChartOverlay>[3],
      null, true, getThemeColors("midnight", "red-up"),
      { showRiskSandbox: false, trigPrice: 0, stopPrice: 0, targetPrice: 0, showChip: true, chipBins: [], bars }
    );

    const pocX = Number(host.dataset.vpvrPocTagX);
    const pocTop = Number(host.dataset.vpvrPocTagY);
    const pocBot = pocTop + Number(host.dataset.vpvrPocTagH);
    const lastY = Number(host.dataset.vpvrLastPriceY);
    expect(pocX).toBeGreaterThanOrEqual(334 + 2);
    expect(pocBot <= lastY - 11 || pocTop >= lastY + 11).toBe(true);
  });

  it("R3 P1-3: 小数历史平移 39.494–83.494 与整数历史窗口 45–87 按原生可见右端价避让（22.40 / 21.60），零覆盖", () => {
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "JetBrains Mono" }));
    const bars = build90Bars();
    expect(bars[84].c).toBe(22.4);
    expect(bars[87].c).toBe(21.6);

    const runCase = (vis: { from: number; to: number }, expectedNativePrice: number, withLastValueApi: boolean) => {
      const pills: Array<{ x: number; y: number; w: number; h: number }> = [];
      const ctx = new Proxy({
        roundRect: vi.fn((x: number, y: number, w: number, h: number) => pills.push({ x, y, w, h })),
        measureText: (t: string) => ({ width: t.length * 5.2 }),
      }, { get: (o, k) => Reflect.get(o, k) ?? vi.fn() }) as unknown as CanvasRenderingContext2D;
      const host = { clientWidth: 380, clientHeight: 390, dataset: {} as DOMStringMap } as unknown as HTMLDivElement;
      const priceToY = (p: number) => 101.92 + (22.4 - p) * 18;
      const candleMock = {
        priceToCoordinate: priceToY,
        ...(withLastValueApi ? { lastValueData: vi.fn(() => ({ noData: false, price: expectedNativePrice })) } : {}),
      };
      paintChartOverlay(
        { width: 0, height: 0, getContext: () => ctx } as unknown as HTMLCanvasElement,
        candleMock as unknown as Parameters<typeof paintChartOverlay>[1],
        host,
        { priceScale: () => ({ width: () => 56 }), timeScale: () => ({ height: () => 26, getVisibleLogicalRange: () => vis }) } as unknown as Parameters<typeof paintChartOverlay>[3],
        null, true, getThemeColors("midnight", "red-up"),
        { showRiskSandbox: false, trigPrice: 0, stopPrice: 0, targetPrice: 0, showChip: true, chipBins: [], bars }
      );
      const axisPill = pills.find((r) => r.x >= 324 + 2)!;
      expect(axisPill).toBeDefined();
      expect(host.dataset.vpvrNativeAxisPrice).toBe(expectedNativePrice.toFixed(2));
      const nativeY = priceToY(expectedNativePrice);
      expect(axisPill.y + axisPill.h <= nativeY - 11 || axisPill.y >= nativeY + 11).toBe(true);
    };

    // Fractional historical pan 39.494..83.494 -> native axis label is bar 84 (22.40), NOT tail bar 89 (21.35)
    runCase({ from: 39.494, to: 83.494 }, 22.4, false);
    runCase({ from: 39.494, to: 83.494 }, 22.4, true);
    // Integer historical window 45..87 -> native axis label is bar 87 (21.60)
    runCase({ from: 45, to: 87 }, 21.6, false);
  });
});
