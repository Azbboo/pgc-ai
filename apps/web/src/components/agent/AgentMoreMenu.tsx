"use client";

import { useEffect, useRef, useState } from "react";
import { BookOpen, ChevronDown, RefreshCw, Sliders, Trophy } from "lucide-react";
import type { WarRoomDrawerTab } from "./WarRoomDrawerModal";

type Props = {
  synced: boolean;
  loading: boolean;
  refresh: () => void;
  showDrawer: (tab: WarRoomDrawerTab) => void;
};

export function AgentMoreMenu({ synced, loading, refresh, showDrawer }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  return (
    <div ref={root} className="relative"
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.stopPropagation();
          close();
        }
      }}>
      <button type="button" ref={trigger} aria-label="更多" aria-expanded={open} className="desk-button"
        onClick={() => setOpen(!open)}>
        {synced && <span className="size-1.5 rounded-full bg-optic" title="已开启自动同步" />}
        更多 <ChevronDown size={13} />
      </button>
      {open && (
        <div role="group" aria-label="精选更多操作"
          className="glass-surface pgc-pop-in absolute right-0 top-full z-40 mt-1 grid w-52 gap-1 rounded-card border border-hairline bg-panel p-1.5 shadow-xl [&>button]:h-9 [&>button]:justify-start [&>button]:gap-2">
          <button className="desk-button" onClick={() => { close(); showDrawer("ledger"); }}>
            <Trophy size={14} /> 战绩复盘与兑现自检
          </button>
          <button className="desk-button" onClick={() => { close(); showDrawer("memories"); }}>
            <BookOpen size={14} /> 交易习惯与错题本
          </button>
          <button className="desk-button" onClick={() => { close(); showDrawer("profile"); }}>
            <Sliders size={14} /> 仓位上限与自动同步
          </button>
          <button className="desk-button" disabled={loading} onClick={() => { close(); refresh(); }}>
            <RefreshCw size={14} /> 刷新简报与精选
          </button>
        </div>
      )}
    </div>
  );
}
