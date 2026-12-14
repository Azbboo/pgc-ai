"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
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
};
type Gesture = { pointer: number; start: number; initial: number; moved: boolean };

export function ChartLevel({ line, y, labelY, project, toPrice, layerHeight, preview }: Props) {
  const gesture = useRef<Gesture | null>(null);
  const handle = useRef<HTMLButtonElement>(null);
  const [proposal, setProposal] = useState<number | null>(null);
  const outside = y < 0 || y > layerHeight;
  const cursor = proposal == null ? y : (project(proposal) ?? y);
  const position = Math.min(layerHeight - 10, Math.max(10, proposal != null ? cursor : labelY));
  const price = proposal ?? line.price;
  const number = fmtPrice(price, Number(price.toFixed(2)) === price ? 2 : 4);

  function cancel() {
    const g = gesture.current;
    gesture.current = null;
    if (g && handle.current?.hasPointerCapture(g.pointer)) handle.current.releasePointerCapture(g.pointer);
    setProposal(null);
  }
  useEffect(() => {
    if (proposal === null) return;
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
  }, [proposal]);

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
    if (px != null && Number.isFinite(px) && px >= 0.01 && px <= 999999) setProposal(Number(px.toFixed(2)));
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
    if (value >= 0.01 && value <= 999999) setProposal(Number(value.toFixed(2)));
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
        className="pointer-events-auto absolute left-1.5 flex h-[22px] -translate-y-1/2 touch-none select-none items-center gap-1 whitespace-nowrap rounded-md bg-panel/95 px-1 text-[11px] font-semibold shadow-md ring-1 ring-current hover:z-10 focus:z-10 focus:outline-none focus:ring-2"
        title="拖动后核对 · ↑ ↓ 调整一分 · 回车核对 · Esc 取消"
        style={{ top: position, cursor: "ns-resize", zIndex: proposal == null ? undefined : 12 }}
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
        {line.label}
        <span className="font-mono-num">{number}</span>
      </button>
    </div>
  );
}
