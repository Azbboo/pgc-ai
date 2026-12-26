"use client";

import { useRef, useState, useEffect, type ReactNode } from "react";
import { ChartNoAxesCombined, Check, ChevronDown, type LucideIcon } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import chan from "./ChanOverlay.module.css";
import styles from "./ChartDesk.module.css";

export function ToolPopover({
  icon: Icon,
  label,
  children,
  above = false,
  note,
}: {
  icon: LucideIcon;
  label: string;
  children: (close: () => void) => ReactNode;
  above?: boolean;
  note?: string;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const closeOutside = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  return (
    <div
      ref={box}
      className={`relative ${styles.popover}`}
      onBlur={(e) => {
        if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          close();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="desk-button"
        title={note ? label + " · " + note : label}
        aria-label={label}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Icon size={16} />
        <span className={styles.medium}>{label}</span>
        {note && <small className={styles.adjusted}>{note}</small>}
        <ChevronDown size={12} className={styles.medium} />
      </button>
      {open && (
        <div
          className={`glass-surface pgc-pop-in absolute z-30 max-h-[min(54dvh,390px)] w-44 overflow-y-auto rounded-xl border border-line-strong p-1.5 text-xs ${above ? "bottom-full right-0 mb-2" : "left-1/2 top-full mt-2 -translate-x-1/2"}`}
        >
          {children(close)}
        </div>
      )}
    </div>
  );
}

export function Indicators({ adjusted }: { adjusted?: boolean }) {
  const visible = useTerminalStore(s => s.showChan);
  const layers = useChanOverlayStore(s => s.layers);
  const toggle = useChanOverlayStore(s => s.toggleLayer);
  const manual = useChanOverlayStore(s => s.toggleChanManual);
  const ma = useTerminalStore((s) => s.showMA);
  const boll = useTerminalStore((s) => s.showBoll);
  const chip = useTerminalStore((s) => s.showChip);
  const td9 = useTerminalStore((s) => s.showTd9);
  const toggleMA = useTerminalStore((s) => s.toggleMA);
  const toggleBoll = useTerminalStore((s) => s.toggleBoll);
  const toggleChip = useTerminalStore((s) => s.toggleChip);
  const toggleTd9 = useTerminalStore((s) => s.toggleTd9);
  const single = useTerminalStore((s) => s.chartLayoutMode === "single");
  const adjust = useTerminalStore((s) => s.klineAdjustMode);
  const setAdjust = useTerminalStore((s) => s.setKlineAdjustMode);
  const options = [
    ["均线", ma, toggleMA],
    ["布林带", boll, toggleBoll],
    ["筹码分布", chip, toggleChip],
    ["神奇九转 (TD9)", td9, toggleTd9],
    ["前复权", adjust === "qfq", () => setAdjust(adjust === "qfq" ? "none" : "qfq")],
  ] as const;
  return (
    <ToolPopover icon={ChartNoAxesCombined} label="指标" note={adjust === "qfq" ? (adjusted === false ? "未复权" : "前复权") : undefined}>
      {() => (<>
        {options.map(([label, checked, toggle]) =>
          !single && (label === "筹码分布" || label === "神奇九转 (TD9)") ? null : (
            <button
              key={label}
              type="button"
              aria-pressed={checked}
              onClick={toggle}
              className="flex h-9 w-full items-center justify-between rounded-md px-2.5 hover:bg-subtle"
            >
              {label}
              {label === "前复权" && checked && adjusted === false ? (
                <span className="text-[11px] text-gold">暂用原价</span>
              ) : (
                checked && <Check size={15} className="text-optic" />
              )}
            </button>
          )
        )}
        <button type="button" aria-pressed={visible} className={chan.toggle} onClick={() => manual(!visible)}>
          缠论结构{visible && <Check size={15} className="text-optic" />}
        </button>
        {visible && <div className={chan.layers}>
          {([["strokes", "笔（含右缘延伸）"], ["pivots", "中枢区间"], ["signals", "买卖点与背驰"],
            ["fractals", "顶底分型"]] as const).map(([key, label]) => (
            <button key={key} type="button" aria-pressed={layers[key]} onClick={() => toggle(key)}>
              {label}<i aria-hidden />
            </button>
          ))}
        </div>}
      </>)}
    </ToolPopover>
  );
}
