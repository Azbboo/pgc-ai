import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { view } from "@/components/advisor/__tests__/advisorFixtures";
import { getThemeColors } from "@/lib/themeColors";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineBar } from "@/types/terminal";
import { computeVisibleVpvr } from "../vpvrCalc";
import { computeTdSequential } from "../tdSequential";
import { computeRangeMeasure } from "../rangeMeasureCalc";
import { paintChartOverlay } from "../chartOverlay";
import { Indicators, ToolPopover } from "../ChartToolPopover";
import { ChartTools } from "../ChartControls";
import { RangeMeasureHud } from "../RangeMeasureHud";

function makeBar(
  index: number,
  c: number,
  extra: Partial<UniversalKlineBar> = {}
): UniversalKlineBar {
  const month = String(Math.floor(index / 28) + 1).padStart(2, "0");
  const day = String((index % 28) + 1).padStart(2, "0");
  return {
    iso: `2026-${month}-${day}`,
    o: extra.o ?? c,
    h: extra.h ?? c * 1.02,
    l: extra.l ?? c * 0.98,
    c,
    prev: extra.prev ?? c,
    pctChg: extra.pctChg ?? 0,
    turnoverYi: extra.turnoverYi ?? 10,
    turnoverKnown: extra.turnoverKnown ?? true,
    hasTrades: extra.hasTrades ?? true,
    vMult: 1,
    ma5: c,
    ma10: c,
    ma20: c,
    ma60: c,
    bollU: c * 1.05,
    bollL: c * 0.95,
    dif: 0,
    dea: 0,
    macd: 0,
    ...extra,
  };
}

function makeTwoRegimeBars(): UniversalKlineBar[] {
  const bars: UniversalKlineBar[] = [];
  // First 40 bars: heavy consolidation around 10.0 - 11.0
  for (let i = 0; i < 40; i++) {
    const c = 10.2 + (i % 5) * 0.15;
    bars.push(makeBar(i, c, { o: c - 0.1, h: c + 0.25, l: c - 0.25, turnoverYi: 35 }));
  }
  // Next 50 bars: breakout rally to 22.0 - 25.0 with heavy turnover near 24.0
  for (let i = 40; i < 90; i++) {
    const c = i < 55 ? 12 + (i - 40) * 0.75 : 23.4 + ((i - 55) % 6) * 0.25;
    bars.push(makeBar(i, c, { o: c - 0.2, h: c + 0.4, l: c - 0.35, turnoverYi: i >= 60 ? 65 : 15 }));
  }
  return bars;
}

const initialDesk = useTerminalStore.getState();

afterEach(() => {
  useTerminalStore.setState(initialDesk);
  vi.restoreAllMocks();
});

describe("vpvrCalc · 动态可见区间筹码分布", () => {
  it("缩放不同可见区间动态产出不同 POC、均成本与获利盘，且绝不读取区间外数据", () => {
    const bars = makeTwoRegimeBars();
    const full = computeVisibleVpvr(bars, { from: 0, to: 89 }, 24.0, 32)!;
    const early = computeVisibleVpvr(bars, { from: 0, to: 39 }, 10.5, 32)!;
    const late = computeVisibleVpvr(bars, { from: 55, to: 89 }, 24.0, 32)!;

    expect(full.bins).toHaveLength(32);
    expect(early.fromIndex).toBe(0);
    expect(early.toIndex).toBe(39);
    expect(late.fromIndex).toBe(55);
    expect(late.toIndex).toBe(89);

    // Early range POC stays strictly inside early price band (~10-11), never contaminated by late 24.0 bars
    expect(early.pocPrice).toBeGreaterThan(9.8);
    expect(early.pocPrice).toBeLessThan(11.3);
    // Late range POC sits strictly inside late price band (~23-25)
    expect(late.pocPrice).toBeGreaterThan(22.8);
    expect(late.pocPrice).toBeLessThan(25.5);
    expect(Math.abs(late.pocPrice - early.pocPrice)).toBeGreaterThan(10);
    expect(late.avgCost).toBeGreaterThan(full.avgCost);

    // 70% Value Area invariants
    const vaShare = full.bins.filter((b) => b.inValueArea).reduce((acc, b) => acc + b.share, 0);
    expect(vaShare).toBeGreaterThanOrEqual(0.7 - 1e-6);
    expect(full.valPrice).toBeLessThanOrEqual(full.pocPrice);
    expect(full.pocPrice).toBeLessThanOrEqual(full.vahPrice);
    expect(full.profitRatioPct).toBeGreaterThanOrEqual(0);
    expect(full.profitRatioPct).toBeLessThanOrEqual(100);
    expect(full.weightMode).toBe("turnover");
  });

  it("visibleRange 为 null 时安全回退末尾 60 根", () => {
    const bars = makeTwoRegimeBars();
    const fallback = computeVisibleVpvr(bars, null, 24.0, 32)!;
    expect(fallback.fromIndex).toBe(30);
    expect(fallback.toIndex).toBe(89);
    expect(fallback.barCount).toBe(60);
  });

  it("一字板平价与单根 bar 零除零/零 NaN，按可见末收正确计算获利盘", () => {
    const flatBars = [0, 1, 2].map((i) =>
      makeBar(i, 15.0, { o: 15.0, h: 15.0, l: 15.0, turnoverYi: 8 })
    );
    const atProfit = computeVisibleVpvr(flatBars, { from: 0, to: 2 }, null, 32)!;
    expect(atProfit.bins).toHaveLength(1);
    expect(atProfit.pocPrice).toBe(15.0);
    expect(atProfit.avgCost).toBe(15.0);
    expect(atProfit.referencePrice).toBe(15.0);
    expect(atProfit.profitRatioPct).toBe(100);
    expect(Number.isFinite(atProfit.pocShare)).toBe(true);

    const dropTail = [
      makeBar(0, 15.0, { o: 15.0, h: 15.0, l: 15.0, turnoverYi: 100 }),
      makeBar(1, 14.0, { o: 14.0, h: 14.0, l: 14.0, turnoverYi: 1 }),
    ];
    const trapped = computeVisibleVpvr(dropTail, { from: 0, to: 1 }, null, 32)!;
    expect(trapped.referencePrice).toBe(14.0);
    expect(trapped.profitRatioPct).toBeLessThan(5);
  });

  it("全区间成交额未知时诚实降级为等权模式，空数组或全停牌返回 null", () => {
    const unknown = [0, 1, 2, 3].map((i) =>
      makeBar(i, 10 + i, { turnoverKnown: false, turnoverYi: 0, hasTrades: i !== 2 })
    );
    const res = computeVisibleVpvr(unknown, { from: 0, to: 3 }, 12, 16)!;
    expect(res.weightMode).toBe("equal");
    expect(res.barCount).toBe(3);
    expect(res.totalWeight).toBe(3);

    expect(computeVisibleVpvr([], null, 10)).toBeNull();
    const halted = [makeBar(0, 10, { turnoverKnown: false, turnoverYi: 0, hasTrades: false })];
    expect(computeVisibleVpvr(halted, null, 10)).toBeNull();
  });
});

describe("tdSequential · 神奇九转严格因果计数", () => {
  it("长度不足 5 安全返回空数组", () => {
    expect(computeTdSequential([makeBar(0, 10), makeBar(1, 11), makeBar(2, 12), makeBar(3, 13)])).toEqual([]);
  });

  it("连续 9 根上涨产出高 1..9、校验 perfected，并在第 10 根开启独立新一轮", () => {
    // 4 seed bars + 10 monotonically rising bars => bars[4..12] count 1..9, bar[13] restarts at 1
    const bars = Array.from({ length: 14 }, (_, i) =>
      makeBar(i, 10 + i, { h: 10.5 + i, l: 9.5 + i })
    );
    const pts = computeTdSequential(bars);
    expect(pts).toHaveLength(10);
    expect(pts.slice(0, 9).map((p) => [p.dir, p.count])).toEqual([
      ["up", 1], ["up", 2], ["up", 3], ["up", 4], ["up", 5],
      ["up", 6], ["up", 7], ["up", 8], ["up", 9],
    ]);
    expect(pts[8].perfected).toBe(true);
    expect(pts[9]).toMatchObject({ index: 13, dir: "up", count: 1, perfected: false });

    // Non-perfected 9: bar 12 and 11 highs are lower than bar 10 high
    const imperfect = bars.map((b, i) => (i === 10 ? { ...b, h: 99 } : b));
    expect(computeTdSequential(imperfect)[8].perfected).toBe(false);
  });

  it("连续 9 根下跌产出低 1..9、平盘双归零、反转中断重置且零未来函数", () => {
    // 4 seed bars at 30, then 9 falling bars, then exact tie at idx 13 (c === c[9]), then rising reversal
    const closes = [30, 30, 30, 30, 29, 28, 27, 26, 25, 24, 23, 22, 21, 24, 28];
    const bars = closes.map((c, i) => makeBar(i, c, { h: c + 0.5, l: c - 0.5 }));
    const pts = computeTdSequential(bars);

    const buyNine = pts.filter((p) => p.dir === "down");
    expect(buyNine.map((p) => p.count)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(buyNine[8]).toMatchObject({ index: 12, count: 9, perfected: true });
    // idx 13 has c=24 === bars[9].c=24 => tie emits nothing and resets both counters
    expect(pts.find((p) => p.index === 13)).toBeUndefined();
    // idx 14 has c=28 > bars[10].c=23 => fresh up count 1
    expect(pts.find((p) => p.index === 14)).toMatchObject({ dir: "up", count: 1 });

    // Strictly causal: mutating bars after index 10 must not change points at index <= 10
    const mutated = bars.map((b, i) => (i > 10 ? { ...b, c: 999, h: 1000, l: 998 } : b));
    expect(computeTdSequential(mutated).filter((p) => p.index <= 10)).toEqual(
      pts.filter((p) => p.index <= 10)
    );
  });
});

describe("rangeMeasureCalc · 交互式区间测距核心算法", () => {
  it("正序与逆序规范化等价，精确计算涨跌、振幅、收盘峰谷最大回撤与周期文案", () => {
    const bars = [
      makeBar(0, 10, { h: 10.5, l: 9.8, turnoverYi: 12 }),
      makeBar(1, 15, { h: 16.0, l: 10.0, turnoverYi: 20 }), // peak 15
      makeBar(2, 12, { h: 15.0, l: 11.5, turnoverYi: 18 }), // -20% from 15
      makeBar(3, 18, { h: 19.0, l: 12.0, turnoverYi: 25 }), // new peak 18
      makeBar(4, 16.2, { h: 18.2, l: 15.5, turnoverYi: 15 }), // -10% from 18
    ];

    const fwd = computeRangeMeasure(bars, 0, 4, "day")!;
    const rev = computeRangeMeasure(bars, 4, 0, "day")!;
    expect(rev).toEqual(fwd);
    expect(fwd.barCount).toBe(5);
    expect(fwd.barCountLabel).toBe("5 交易日");
    expect(fwd.deltaPrice).toBeCloseTo(6.2, 6);
    expect(fwd.deltaPct).toBeCloseTo(62.0, 6);
    expect(fwd.highestHigh).toBe(19.0);
    expect(fwd.lowestLow).toBe(9.8);
    expect(fwd.amplitudePct).toBeCloseTo(((19.0 - 9.8) / 9.8) * 100, 5);
    expect(fwd.maxDrawdownPct).toBeCloseTo(-20.0, 6);
    expect(fwd.totalTurnoverYi).toBeCloseTo(90, 6);
    expect(fwd.partialTurnover).toBe(false);

    expect(computeRangeMeasure(bars, 1, 3, "week")!.barCountLabel).toBe("3 根周线");
    expect(computeRangeMeasure(bars, 1, 3, "month")!.barCountLabel).toBe("3 根月线");
    expect(computeRangeMeasure(bars, 2, 2, "day")!.maxDrawdownPct).toBe(0);
    expect(computeRangeMeasure([], 0, 1, "day")).toBeNull();
    expect(computeRangeMeasure(bars, NaN, 2, "day")).toBeNull();
  });

  it("未知成交额返回 null 绝不伪造 0.00 亿，部分已知标注 partialTurnover", () => {
    const unknown = [0, 1, 2].map((i) => makeBar(i, 10 + i, { turnoverKnown: false, turnoverYi: 0 }));
    const r1 = computeRangeMeasure(unknown, 0, 2, "day")!;
    expect(r1.totalTurnoverYi).toBeNull();
    expect(r1.knownTurnoverBars).toBe(0);

    const mixed = [
      makeBar(0, 10, { turnoverKnown: true, turnoverYi: 12.5 }),
      makeBar(1, 11, { turnoverKnown: false, turnoverYi: 999 }),
    ];
    const r2 = computeRangeMeasure(mixed, 0, 1, "day")!;
    expect(r2.totalTurnoverYi).toBeCloseTo(12.5, 6);
    expect(r2.knownTurnoverBars).toBe(1);
    expect(r2.partialTurnover).toBe(true);
  });
});

describe("chartOverlay · Canvas 渲染与双主题清理", () => {
  function runOverlay(
    theme: "midnight" | "daylight",
    visRange: { from: number; to: number },
    flags: { showChip: boolean; showTd9: boolean; withMeasure: boolean }
  ) {
    vi.stubGlobal("window", { devicePixelRatio: 1 });
    vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: () => "JetBrains Mono" }));
    const texts: string[] = [];
    const clips: number[][] = [];
    const ctx = new Proxy(
      {
        fillText: vi.fn((text: string) => texts.push(text)),
        strokeText: vi.fn(),
        rect: vi.fn((x: number, y: number, w: number, h: number) => clips.push([x, y, w, h])),
        measureText: (t: string) => ({ width: t.length * 6.5 }),
      },
      { get: (obj, key) => Reflect.get(obj, key) ?? vi.fn() }
    ) as unknown as CanvasRenderingContext2D;
    const canvas = { width: 0, height: 0, getContext: () => ctx } as unknown as HTMLCanvasElement;
    const host = { clientWidth: 720, clientHeight: 420, dataset: {} as DOMStringMap } as unknown as HTMLDivElement;
    const bars = makeTwoRegimeBars();
    const tdPoints = computeTdSequential(bars);
    const setMarkers = vi.fn();

    paintChartOverlay(
      canvas,
      { priceToCoordinate: (p: number) => 260 - (p - 9) * 12, setMarkers } as unknown as Parameters<typeof paintChartOverlay>[1],
      host,
      {
        priceScale: () => ({ width: () => 64 }),
        timeScale: () => ({
          height: () => 26,
          getVisibleLogicalRange: () => visRange,
          logicalToCoordinate: (idx: number) => 20 + (idx - visRange.from) * 12,
          options: () => ({ barSpacing: 12 }),
        }),
      } as unknown as Parameters<typeof paintChartOverlay>[3],
      null,
      true,
      getThemeColors(theme, "red-up"),
      {
        showRiskSandbox: false,
        trigPrice: 0,
        stopPrice: 0,
        targetPrice: 0,
        showChip: flags.showChip,
        chipBins: [],
        bars,
        currentPrice: 24.0,
        showTd9: flags.showTd9,
        tdPoints,
        measure: flags.withMeasure
          ? { startIndex: 55, endIndex: 70, startIso: bars[55].iso, endIso: bars[70].iso, deltaPct: 12.5 }
          : null,
      }
    );

    return { texts, clips, host, setMarkers };
  }

  it("开启 VPVR + TD9 + 测距时绘制动态筹码峰/获利盘/高9，不碰 setMarkers 且缩放实时重算", () => {
    const wide = runOverlay("midnight", { from: 0, to: 89 }, { showChip: true, showTd9: true, withMeasure: true });
    const zoomed = runOverlay("daylight", { from: 55, to: 89 }, { showChip: true, showTd9: true, withMeasure: false });

    expect(wide.setMarkers).not.toHaveBeenCalled();
    expect(wide.texts.some((t) => /^(POC |¥)\d+\.\d{2}$/.test(t))).toBe(true);
    expect(wide.texts.some((t) => (t.includes("获利盘") || t.includes("区间获利")) && t.includes("均成本"))).toBe(true);
    expect(wide.texts.some((t) => t === "高9")).toBe(true);
    expect(wide.texts.join(" ")).not.toMatch(/NaN|Infinity|undefined/);
    expect(zoomed.host.dataset.vpvrPoc).not.toBe(wide.host.dataset.vpvrPoc);
    expect(Number(wide.host.dataset.td9Visible)).toBeGreaterThan(0);

    // Turning off clears datasets cleanly
    const off = runOverlay("midnight", { from: 0, to: 89 }, { showChip: false, showTd9: false, withMeasure: false });
    expect(off.host.dataset.vpvrPoc).toBeUndefined();
    expect(off.host.dataset.td9Visible).toBeUndefined();
  });
});

describe("UI 集成 · 指标开关、底栏测距互斥与测距浮条", () => {
  it("指标菜单包含神奇九转 (TD9) 且点击实时切换 showTd9 状态", () => {
    expect(useTerminalStore.getState().showTd9).toBe(false);
    function Menu() {
      const element = Indicators({});
      expect(element.type).toBe(ToolPopover);
      return element.props.children(vi.fn());
    }
    const rendered = view(<Menu />);
    expect(rendered.html).toContain("神奇九转 (TD9)");
    rendered.click("神奇九转 (TD9)");
    expect(useTerminalStore.getState().showTd9).toBe(true);
    view(<Menu />).click("神奇九转 (TD9)");
    expect(useTerminalStore.getState().showTd9).toBe(false);
  });

  it("ChartTools 渲染测距开关并反映 aria-pressed 互斥状态", () => {
    let measureOn = false;
    let studyOn = true;
    const toggleMeasure = vi.fn(() => {
      studyOn = false;
      measureOn = !measureOn;
    });
    const toggleSelection = vi.fn(() => {
      measureOn = false;
      studyOn = !studyOn;
    });

    const v1 = view(
      <ChartTools
        tacticalActive={false}
        ruler={false}
        toggleRuler={vi.fn()}
        selecting={studyOn}
        toggleSelection={toggleSelection}
        measuring={measureOn}
        toggleMeasure={toggleMeasure}
      />
    );
    expect(v1.html).toContain('aria-label="测距"');
    v1.click("测距");
    expect(toggleMeasure).toHaveBeenCalledOnce();
    expect(measureOn).toBe(true);
    expect(studyOn).toBe(false);
  });

  it("RangeMeasureHud 正确渲染待选提示、完整量化指标与未知成交额降级，点击关闭触发 onClear", () => {
    const onClear = vi.fn();
    expect(renderToStaticMarkup(<RangeMeasureHud mode={false} result={null} anchorIso={null} onClear={onClear} />)).toBe("");

    const promptHtml = renderToStaticMarkup(<RangeMeasureHud mode result={null} anchorIso={null} onClear={onClear} />);
    expect(promptHtml).toContain("点击或拖拽两根 K 线测量区间涨跌与回撤");

    const anchorHtml = renderToStaticMarkup(<RangeMeasureHud mode result={null} anchorIso="2026-03-01" onClear={onClear} />);
    expect(anchorHtml).toContain("已选起点 2026-03-01");

    const res = computeRangeMeasure(
      [makeBar(0, 10, { turnoverKnown: false, turnoverYi: 0 }), makeBar(1, 12, { h: 12.6, l: 9.8, turnoverKnown: false, turnoverYi: 0 })],
      0,
      1,
      "day"
    )!;
    const rendered = view(<RangeMeasureHud mode result={res} anchorIso={null} onClear={onClear} />);
    expect(rendered.html).toContain("2 交易日");
    expect(rendered.html).toContain("+20.00%");
    expect(rendered.html).toContain("最大回撤");
    expect(rendered.html).toContain("0.00%");
    expect(rendered.html).toContain("—");
    expect(rendered.html).not.toMatch(/NaN|Infinity|undefined|0\.00亿/);

    // Click close button via captured props
    const closeBtn = vi.mocked(React.createElement).mock.calls.find(
      ([tag, props]) => tag === "button" && (props as Record<string, unknown>)?.["aria-label"] === "清除测距"
    );
    (closeBtn?.[1] as { onClick: () => void }).onClick();
    expect(onClear).toHaveBeenCalledOnce();
  });
});
