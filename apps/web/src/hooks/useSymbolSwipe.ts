"use client";

import { useRef, type TouchEvent } from "react";

type Start = { id: number; x: number; y: number; at: number; symbol: string };

export function swipeStep(dx: number, dy: number, elapsed: number) {
  if (elapsed < 0 || elapsed > 900 || Math.abs(dx) < 48 || Math.abs(dy) * 1.8 > Math.abs(dx)) return 0;
  return dx < 0 ? 1 : -1;
}

/** Bind only to quote/preview headings. Leave plot panning and pinch zoom to the chart. */
export function useSymbolSwipe(symbol: string, step: (delta: -1 | 1) => void, enabled = true) {
  const start = useRef<Start | null>(null);
  function cancel() { start.current = null; }
  function begin(event: TouchEvent) {
    cancel();
    if (!enabled || event.touches.length !== 1 || !(event.target instanceof Element)) return;
    if (event.target.closest("a,button,input,textarea,select,[role=button],[contenteditable]")) return;
    const point = event.touches[0];
    // Keep system back/forward gestures at the screen edges.
    if (point.clientX < 24 || point.clientX > window.innerWidth - 24) return;
    start.current = { id: point.identifier, x: point.clientX, y: point.clientY, at: event.timeStamp, symbol };
  }
  function move(event: TouchEvent) {
    const origin = start.current;
    const point = event.touches[0];
    if (!origin) return;
    if (event.touches.length !== 1 || point.identifier !== origin.id ||
        Math.abs(point.clientY - origin.y) > Math.max(14, Math.abs(point.clientX - origin.x))) cancel();
  }
  function finish(event: TouchEvent) {
    const origin = start.current;
    cancel();
    const point = event.changedTouches[0];
    if (!enabled || !origin || origin.symbol !== symbol || event.touches.length || point?.identifier !== origin.id) return;
    const direction = swipeStep(point.clientX - origin.x, point.clientY - origin.y, event.timeStamp - origin.at);
    if (direction) step(direction);
  }
  return {
    style: { touchAction: enabled ? "pan-y pinch-zoom" : "auto" },
    onTouchStart: begin, onTouchMove: move, onTouchEnd: finish, onTouchCancel: cancel,
  };
}
