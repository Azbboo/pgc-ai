"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { GripVertical } from "lucide-react";
import { fmtPrice } from "@/lib/formatters";
import type { MonitorRule } from "@/types/terminal";
import type { Level } from "@/components/trade/planModel";

export type Line = {
  id: string;
  label: string;
  tone: string;
  price: number;
  level?: Level;
  rule?: MonitorRule;
};

type Props = {
  line: Line;
  y: number;
  labelY: number;
  layerHeight: number;
  project: (price: number) => number | null;
  toPrice: (y: number) => number | null;
  preview: (line: Line, price: number) => void;
  onDragChange?: (id: string, price: number | null) => void;
};
type Gesture = { pointer: number; start: number; initial: number; moved: boolean };

export function ChartLevel({ line, y, labelY, project, toPrice, layerHeight, preview, onDragChange }: Props) {
  const gesture = useRef<Gesture | null>(null);
  const handle = useRef<HTMLButtonElement>(null);
  const [proposal, setProposal] = useState<number | null>(null);
  const outside = y < 0 || y > layerHeight;
  const projected = proposal == null ? null : project(proposal);
  const cursor = projected != null && Number.isFinite(projected) ? projected : y;
  const position = Math.min(layerHeight - 10, Math.max(10, proposal != null ? cursor : labelY));
  const price = proposal ?? line.price;
  const number = fmtPrice(price, Number(price.toFixed(2)) === price ? 2 : 4);

  function update(value: number) {
    const nextPrice = Number(value.toFixed(2));
    setProposal(nextPrice);
    onDragChange?.(line.id, nextPrice);
  }
  const cancel = useCallback(() => {
    const g = gesture.current;
    gesture.current = null;
    if (g && handle.current?.hasPointerCapture(g.pointer)) handle.current.releasePointerCapture(g.pointer);
    setProposal(null);
    onDragChange?.(line.id, null);
  }, [line.id, onDragChange]);
  const changing = proposal !== null;
  useEffect(() => {
    if (!changing) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        cancel();
      }
    };
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("blur", cancel);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("blur", cancel);
    };
  }, [changing, cancel]);

  function down(e: PointerEvent<HTMLButtonElement>) {
    if (e.button !== 0 || !e.isPrimary) return;
    e.stopPropagation();
    e.currentTarget.focus({ preventScroll: true });
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current = { pointer: e.pointerId, start: e.clientY, initial: outside ? labelY : y, moved: false };
    setProposal(line.price);
  }
  function move(e: PointerEvent<HTMLButtonElement>) {
    const g = gesture.current;
    if (!g || g.pointer !== e.pointerId) return;
    const delta = e.clientY - g.start;
    if (Math.abs(delta) < 3 && !g.moved) return;
    g.moved = true;
    const px = toPrice(Math.min(layerHeight, Math.max(0, g.initial + delta)));
    if (px != null && Number.isFinite(px) && px >= 0.01 && px <= 999999) update(px);
  }
  function up(e: PointerEvent<HTMLButtonElement>) {
    const g = gesture.current;
    if (!g || g.pointer !== e.pointerId) return;
    cancel();
    if (!g.moved || price !== line.price) preview(line, price);
  }
  function key(e: KeyboardEvent<HTMLButtonElement>) {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.stopPropagation();
    e.preventDefault();
    const value = price + (e.key === "ArrowUp" ? 1 : -1) * (e.shiftKey ? 1 : 0.01);
    if (value >= 0.01 && value <= 999999) update(value);
  }

  return (
    <div className={line.tone}>
      {cursor >= 0 && cursor <= layerHeight && (
        <div
          className="absolute inset-x-0 border-t border-dashed border-current opacity-70"
          style={{ top: cursor }}
        />
      )}
      <button
        type="button"
        ref={handle}
        className="pointer-events-auto absolute left-1.5 flex h-[22px] -translate-y-1/2 touch-none select-none items-center gap-1 whitespace-nowrap rounded-md bg-panel/95 px-1 text-[11px] font-semibold shadow-md ring-1 ring-current hover:z-10 focus:z-10 focus:shadow-none focus:ring-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink1"
        title="拖动调价 · ↑ ↓ 调整一分 · 回车确认 · Esc 取消"
        style={{ top: position, maxWidth: 124, cursor: "ns-resize", zIndex: proposal == null ? undefined : 12 }}
        aria-label={line.label + " " + number + "，拖动或按上下来调整"}
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={up}
        onPointerCancel={cancel}
        onLostPointerCapture={() => {
          if (gesture.current) cancel();
        }}
        onClick={(e) => {
          if (e.detail === 0) {
            cancel();
            preview(line, price);
          }
        }}
        onBlur={cancel}
        onKeyDown={key}
        onDoubleClick={(e) => e.stopPropagation()}
      >
        <GripVertical size={11} />
        {cursor < 0 ? "↑ " : cursor > layerHeight ? "↓ " : ""}
        <span className="truncate">{line.label}</span>
        <span className="font-mono-num shrink-0">{number}</span>
      </button>
    </div>
  );
}
