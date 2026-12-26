"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { IChartApi } from "lightweight-charts";
import type { KlinePeriod, UniversalKlineBar } from "@/types/terminal";
import { computeRangeMeasure, type RangeMeasureResult } from "./rangeMeasureCalc";
import type { MeasureVisual } from "./chartOverlay";

interface Params {
  hostRef: RefObject<HTMLDivElement | null>;
  chartRef: RefObject<IChartApi | null>;
  bars: readonly UniversalKlineBar[];
  period: KlinePeriod;
  resetKey: string;
  measureMode: boolean;
  disabled: boolean;
  onExitMode?: () => void;
}

type Selection = { anchor: number; target: number | null };

function isInteractiveTarget(target: EventTarget | null): boolean {
  return (
    target instanceof Element &&
    Boolean(target.closest("button, a, input, select, textarea, [role='button'], [data-range-hud='true']"))
  );
}

/** Pointer + Shift+Drag + Escape controller for interactive K-line range measurement. */
export function useRangeMeasure({
  hostRef, chartRef, bars, period, resetKey, measureMode, disabled, onExitMode,
}: Params) {
  const [sel, setSel] = useState<Selection | null>(null);
  const selRef = useRef(sel);
  selRef.current = sel;
  const modeRef = useRef(measureMode);
  modeRef.current = measureMode;
  const barsRef = useRef(bars);
  barsRef.current = bars;
  const exitRef = useRef(onExitMode);
  exitRef.current = onExitMode;
  const prevModeRef = useRef(measureMode);

  useEffect(() => { setSel(null); }, [resetKey, period, disabled]);
  useEffect(() => {
    if (prevModeRef.current && !measureMode) setSel(null);
    prevModeRef.current = measureMode;
  }, [measureMode]);

  const clear = useCallback(() => {
    setSel(null);
    exitRef.current?.();
  }, []);

  const active = measureMode || sel !== null;
  useEffect(() => {
    if (!active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setSel(null);
      exitRef.current?.();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [active]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || disabled) return;
    let drag: { id: number; kind: "mode" | "shift"; anchor: number; startX: number; moved: boolean } | null = null;

    const toBarIndex = (clientX: number, clientY: number, strict: boolean): number | null => {
      const scale = chartRef.current?.timeScale();
      const list = barsRef.current;
      if (!scale || !list.length) return null;
      const rect = host.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const plotW = scale.width();
      if (strict && (x < 0 || x > plotW || y < 0 || y > (rect.height - scale.height()) * 0.76)) return null;
      const logical = scale.coordinateToLogical(Math.max(0, Math.min(plotW, x)));
      if (logical === null || !Number.isFinite(logical)) return null;
      return Math.max(0, Math.min(list.length - 1, Math.round(logical)));
    };

    const onDown = (e: PointerEvent) => {
      if (!e.isPrimary || e.button !== 0 || isInteractiveTarget(e.target)) return;
      const inMode = modeRef.current;
      const isShift = e.shiftKey && !inMode;
      if (!inMode && !isShift) return;
      const idx = toBarIndex(e.clientX, e.clientY, true);
      if (idx === null) return;
      e.preventDefault();
      e.stopPropagation();
      if (inMode && selRef.current && selRef.current.target === null) {
        setSel({ anchor: selRef.current.anchor, target: idx });
        drag = null;
        return;
      }
      drag = { id: e.pointerId, kind: isShift ? "shift" : "mode", anchor: idx, startX: e.clientX, moved: false };
      setSel(isShift ? { anchor: idx, target: idx } : { anchor: idx, target: null });
      try { host.setPointerCapture?.(e.pointerId); } catch { /* ignore */ }
    };

    const onMove = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      e.preventDefault();
      e.stopPropagation();
      const idx = toBarIndex(e.clientX, e.clientY, false);
      if (idx === null) return;
      if (!drag.moved && (Math.abs(e.clientX - drag.startX) >= 4 || idx !== drag.anchor)) drag.moved = true;
      if (drag.moved) setSel({ anchor: drag.anchor, target: idx });
    };

    const finish = (e: PointerEvent) => {
      if (!drag || drag.id !== e.pointerId) return;
      const done = drag;
      drag = null;
      try { if (host.hasPointerCapture?.(e.pointerId)) host.releasePointerCapture(e.pointerId); } catch { /* ignore */ }
      if (done.kind === "shift" && !done.moved) setSel(null);
    };

    host.addEventListener("pointerdown", onDown, true);
    host.addEventListener("pointermove", onMove, true);
    host.addEventListener("pointerup", finish, true);
    host.addEventListener("pointercancel", finish, true);
    return () => {
      host.removeEventListener("pointerdown", onDown, true);
      host.removeEventListener("pointermove", onMove, true);
      host.removeEventListener("pointerup", finish, true);
      host.removeEventListener("pointercancel", finish, true);
    };
  }, [hostRef, chartRef, disabled]);

  const result: RangeMeasureResult | null = useMemo(
    () => (sel && sel.target !== null ? computeRangeMeasure(bars, sel.anchor, sel.target, period) : null),
    [bars, sel, period]
  );

  const visual: MeasureVisual | null = useMemo(() => {
    if (result) return { startIndex: result.startIndex, endIndex: result.endIndex, startIso: result.startIso, endIso: result.endIso, deltaPct: result.deltaPct };
    if (sel && bars[sel.anchor]) return { startIndex: sel.anchor, endIndex: sel.anchor, startIso: bars[sel.anchor].iso, endIso: bars[sel.anchor].iso, deltaPct: null };
    return null;
  }, [result, sel, bars]);

  const anchorIso = sel && sel.target === null ? (bars[sel.anchor]?.iso ?? null) : null;
  return { result, visual, anchorIso, clear };
}
