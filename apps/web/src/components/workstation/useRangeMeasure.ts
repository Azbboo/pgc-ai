"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { IChartApi } from "lightweight-charts";
import type { KlinePeriod, UniversalKlineBar } from "@/types/terminal";
import { computeRangeMeasure, type RangeMeasureResult } from "./rangeMeasureCalc";
import type { MeasureVisual } from "./chartOverlay";

const disposedCharts = new WeakSet<IChartApi>();

/** Record a chart instance as disposed before `chart.remove()` so cleanup never calls applyOptions on it. */
export function markChartDisposed(chart: IChartApi | null | undefined) {
  if (chart) disposedCharts.add(chart);
}

interface Params {
  hostRef: RefObject<HTMLDivElement | null>;
  chartRef: RefObject<IChartApi | null>;
  bars: readonly UniversalKlineBar[];
  period: KlinePeriod;
  resetKey: string;
  chartKey: string;
  measureMode: boolean;
  disabled: boolean;
  onExitMode?: () => void;
}

type Selection = { anchorIso: string; targetIso: string | null };
type DragState = {
  id: number;
  kind: "mode" | "shift" | "touch";
  anchorIso: string;
  startX: number;
  moved: boolean;
  epoch: number;
};
type ScrollConfig = {
  mouseWheel?: boolean;
  pressedMouseMove?: boolean;
  horzTouchDrag?: boolean;
  vertTouchDrag?: boolean;
};

const DEFAULT_SCROLL: ScrollConfig = {
  mouseWheel: true,
  pressedMouseMove: true,
  horzTouchDrag: true,
  vertTouchDrag: true,
};
const TOUCH_COMPAT_MOUSE_MS = 500;

function isInteractiveTarget(target: EventTarget | null): boolean {
  return (
    target instanceof Element &&
    Boolean(target.closest("button, a, input, select, textarea, [role='button'], [data-range-hud='true']"))
  );
}

/**
 * Pointer (mouse/pen) + Touch (single-channel) + Shift+Drag + Escape controller for K-line range measurement.
 * Guards against disposed lightweight-charts instances, deduplicates touch/pointer events for two-tap mobile
 * measurement, anchors by immutable ISO date, and locks native scroll/touch panning during measurement.
 */
export function useRangeMeasure({
  hostRef, chartRef, bars, period, resetKey, chartKey, measureMode, disabled, onExitMode,
}: Params) {
  const [sel, setSel] = useState<Selection | null>(null);
  const [shiftDragging, setShiftDragging] = useState(false);

  const selRef = useRef(sel);
  selRef.current = sel;
  const modeRef = useRef(measureMode);
  modeRef.current = measureMode;
  const disabledRef = useRef(disabled);
  disabledRef.current = disabled;
  const barsRef = useRef(bars);
  barsRef.current = bars;
  const exitRef = useRef(onExitMode);
  exitRef.current = onExitMode;
  const prevModeRef = useRef(measureMode);

  const dragRef = useRef<DragState | null>(null);
  const epochRef = useRef(0);
  const lastTouchTsRef = useRef(0);
  const savedScrollRef = useRef<{ chart: IChartApi; opts: ScrollConfig } | null>(null);

  const safeApplyScroll = useCallback((chart: IChartApi | null | undefined, opts: ScrollConfig) => {
    if (!chart || disposedCharts.has(chart) || chartRef.current !== chart) return;
    try {
      chart.applyOptions?.({ handleScroll: opts });
    } catch { /* chart already disposed */ }
  }, [chartRef]);

  const unlockScroll = useCallback(() => {
    const saved = savedScrollRef.current;
    if (!saved) return;
    savedScrollRef.current = null;
    safeApplyScroll(saved.chart, saved.opts);
  }, [safeApplyScroll]);

  const lockScroll = useCallback(() => {
    const chart = chartRef.current;
    if (!chart || disposedCharts.has(chart)) return;
    if (savedScrollRef.current?.chart === chart) return;
    if (savedScrollRef.current) unlockScroll();
    let opts: ScrollConfig = { ...DEFAULT_SCROLL };
    try {
      const raw = chart.options?.().handleScroll;
      if (typeof raw === "object" && raw !== null) opts = { ...raw };
    } catch {
      return;
    }
    savedScrollRef.current = { chart, opts };
    safeApplyScroll(chart, { ...opts, pressedMouseMove: false, horzTouchDrag: false, vertTouchDrag: false });
  }, [chartRef, safeApplyScroll, unlockScroll]);

  const abortDrag = useCallback(() => {
    epochRef.current += 1;
    const activeDrag = dragRef.current;
    dragRef.current = null;
    setShiftDragging(false);
    if (activeDrag && activeDrag.kind !== "touch") {
      const host = hostRef.current;
      try {
        if (host?.hasPointerCapture?.(activeDrag.id)) host.releasePointerCapture(activeDrag.id);
      } catch { /* ignore already released */ }
    }
    if (!modeRef.current || disabledRef.current) unlockScroll();
  }, [hostRef, unlockScroll]);

  useEffect(() => {
    abortDrag();
    setSel(null);
  }, [resetKey, period, disabled, abortDrag]);

  useEffect(() => {
    if (prevModeRef.current && !measureMode) {
      abortDrag();
      setSel(null);
    }
    prevModeRef.current = measureMode;
  }, [measureMode, abortDrag]);

  const scrollLocked = (measureMode || shiftDragging) && !disabled;
  useEffect(() => {
    if (!scrollLocked) {
      unlockScroll();
      return;
    }
    lockScroll();
    return () => unlockScroll();
  }, [scrollLocked, chartKey, lockScroll, unlockScroll]);

  useEffect(() => {
    if (!sel) return;
    const hasAnchor = bars.some((b) => b.iso === sel.anchorIso);
    const hasTarget = sel.targetIso === null || bars.some((b) => b.iso === sel.targetIso);
    if (!hasAnchor || !hasTarget) setSel(null);
  }, [bars, sel]);

  const clear = useCallback(() => {
    abortDrag();
    setSel(null);
    exitRef.current?.();
  }, [abortDrag]);

  const active = measureMode || sel !== null || shiftDragging;
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      abortDrag();
      setSel(null);
      exitRef.current?.();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [active, abortDrag]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || disabled) return;

    const toBar = (clientX: number, clientY: number, strict: boolean): UniversalKlineBar | null => {
      const chart = chartRef.current;
      if (!chart || disposedCharts.has(chart)) return null;
      const scale = chart.timeScale?.();
      const list = barsRef.current;
      if (!scale || !list.length) return null;
      const rect = host.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const plotW = scale.width();
      if (strict && (x < 0 || x > plotW || y < 0 || y > (rect.height - scale.height()) * 0.76)) return null;
      const logical = scale.coordinateToLogical(Math.max(0, Math.min(plotW, x)));
      if (logical === null || !Number.isFinite(logical)) return null;
      return list[Math.max(0, Math.min(list.length - 1, Math.round(logical)))] ?? null;
    };

    const startGesture = (
      id: number, kind: DragState["kind"], clientX: number, clientY: number, e: Event
    ) => {
      const bar = toBar(clientX, clientY, true);
      if (!bar) return;
      e.preventDefault();
      e.stopPropagation();
      if (kind !== "shift" && selRef.current && selRef.current.targetIso === null) {
        dragRef.current = null;
        setSel({ anchorIso: selRef.current.anchorIso, targetIso: bar.iso });
        return;
      }
      if (kind === "shift") {
        lockScroll();
        setShiftDragging(true);
      }
      const epoch = ++epochRef.current;
      dragRef.current = { id, kind, anchorIso: bar.iso, startX: clientX, moved: false, epoch };
      setSel(kind === "shift" ? { anchorIso: bar.iso, targetIso: bar.iso } : { anchorIso: bar.iso, targetIso: null });
      if (kind !== "touch") {
        try { host.setPointerCapture?.(id); } catch { /* ignore */ }
      }
    };

    const updateGesture = (clientX: number, clientY: number, e: Event) => {
      const d = dragRef.current;
      if (!d || d.epoch !== epochRef.current) return;
      if (disabledRef.current || (d.kind !== "shift" && !modeRef.current)) {
        abortDrag();
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      const bar = toBar(clientX, clientY, false);
      if (!bar) return;
      if (!d.moved && (Math.abs(clientX - d.startX) >= 4 || bar.iso !== d.anchorIso)) d.moved = true;
      if (d.moved) setSel({ anchorIso: d.anchorIso, targetIso: bar.iso });
    };

    const finishGesture = (expectedId: number) => {
      const d = dragRef.current;
      if (!d || d.id !== expectedId) return;
      const wasUnmovedShift = d.kind === "shift" && !d.moved;
      abortDrag();
      if (wasUnmovedShift) setSel(null);
    };

    // Pointer channel strictly handles mouse/pen; touch events belong exclusively to touchstart/touchmove/touchend.
    const onPointerDown = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      if (e.pointerType === "mouse" && Date.now() - lastTouchTsRef.current < TOUCH_COMPAT_MOUSE_MS) return;
      if (!e.isPrimary || e.button !== 0 || isInteractiveTarget(e.target)) return;
      if (dragRef.current?.kind === "touch") return;
      const inMode = modeRef.current;
      const isShift = e.shiftKey && !inMode;
      if (!inMode && !isShift) return;
      startGesture(e.pointerId, isShift ? "shift" : "mode", e.clientX, e.clientY, e);
    };

    const onPointerMove = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      const d = dragRef.current;
      if (!d || d.kind === "touch" || d.id !== e.pointerId) return;
      updateGesture(e.clientX, e.clientY, e);
    };

    const onPointerUp = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      if (dragRef.current?.kind !== "touch") finishGesture(e.pointerId);
    };

    const onLostCapture = () => {
      if (dragRef.current && dragRef.current.kind !== "touch") abortDrag();
    };

    const onTouchStart = (e: TouchEvent) => {
      if (!modeRef.current || e.touches.length !== 1 || isInteractiveTarget(e.target)) return;
      if (dragRef.current) {
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      lastTouchTsRef.current = Date.now();
      const t = e.touches[0];
      startGesture(t.identifier, "touch", t.clientX, t.clientY, e);
    };

    const onTouchMove = (e: TouchEvent) => {
      if (!modeRef.current) return;
      const d = dragRef.current;
      if (!d) return;
      e.preventDefault();
      e.stopPropagation();
      if (d.kind !== "touch") return;
      lastTouchTsRef.current = Date.now();
      const t = Array.from(e.touches).find((item) => item.identifier === d.id);
      if (t) updateGesture(t.clientX, t.clientY, e);
    };

    const onTouchEnd = (e: TouchEvent) => {
      const d = dragRef.current;
      if (!d || d.kind !== "touch") {
        if (modeRef.current && e.changedTouches.length > 0) lastTouchTsRef.current = Date.now();
        return;
      }
      lastTouchTsRef.current = Date.now();
      const ended = Array.from(e.changedTouches).some((item) => item.identifier === d.id);
      if (ended) finishGesture(d.id);
    };

    host.addEventListener("pointerdown", onPointerDown, true);
    host.addEventListener("pointermove", onPointerMove, true);
    host.addEventListener("pointerup", onPointerUp, true);
    host.addEventListener("pointercancel", onPointerUp, true);
    host.addEventListener("lostpointercapture", onLostCapture, true);
    host.addEventListener("touchstart", onTouchStart, { capture: true, passive: false });
    host.addEventListener("touchmove", onTouchMove, { capture: true, passive: false });
    host.addEventListener("touchend", onTouchEnd, true);
    host.addEventListener("touchcancel", onTouchEnd, true);
    return () => {
      abortDrag();
      host.removeEventListener("pointerdown", onPointerDown, true);
      host.removeEventListener("pointermove", onPointerMove, true);
      host.removeEventListener("pointerup", onPointerUp, true);
      host.removeEventListener("pointercancel", onPointerUp, true);
      host.removeEventListener("lostpointercapture", onLostCapture, true);
      host.removeEventListener("touchstart", onTouchStart, true);
      host.removeEventListener("touchmove", onTouchMove, true);
      host.removeEventListener("touchend", onTouchEnd, true);
      host.removeEventListener("touchcancel", onTouchEnd, true);
    };
  }, [hostRef, chartRef, disabled, abortDrag, lockScroll]);

  const resolved = useMemo(() => {
    if (!sel) return null;
    const anchorIdx = bars.findIndex((b) => b.iso === sel.anchorIso);
    if (anchorIdx < 0) return null;
    if (sel.targetIso === null) return { anchorIdx, targetIdx: null as number | null };
    const targetIdx = bars.findIndex((b) => b.iso === sel.targetIso);
    if (targetIdx < 0) return null;
    return { anchorIdx, targetIdx };
  }, [bars, sel]);

  const result: RangeMeasureResult | null = useMemo(
    () => (resolved && resolved.targetIdx !== null ? computeRangeMeasure(bars, resolved.anchorIdx, resolved.targetIdx, period) : null),
    [bars, resolved, period]
  );

  const visual: MeasureVisual | null = useMemo(() => {
    if (result) {
      return {
        startIndex: result.startIndex, endIndex: result.endIndex,
        startIso: result.startIso, endIso: result.endIso, deltaPct: result.deltaPct,
      };
    }
    if (resolved && bars[resolved.anchorIdx]) {
      const b = bars[resolved.anchorIdx];
      return { startIndex: resolved.anchorIdx, endIndex: resolved.anchorIdx, startIso: b.iso, endIso: b.iso, deltaPct: null };
    }
    return null;
  }, [result, resolved, bars]);

  const anchorIso = resolved && resolved.targetIdx === null ? (bars[resolved.anchorIdx]?.iso ?? null) : null;
  return { result, visual, anchorIso, clear };
}
