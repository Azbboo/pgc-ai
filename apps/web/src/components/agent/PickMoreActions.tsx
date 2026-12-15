"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, LineChart, MessageSquare, Star } from "lucide-react";
import { FollowToggleButton } from "@/components/shared/FollowToggleButton";
import type { AgentPickItem } from "@/types/tradingAgent";
import { DismissPick } from "./DismissPick";

type Props = {
  pick: AgentPickItem;
  actingKey: string;
  watch: () => void;
  inspect: () => void;
  ask: () => void;
  dismiss: () => void;
};

export function PickMoreActions({ pick, actingKey, watch, inspect, ask, dismiss }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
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
    button.current?.focus({ preventScroll: true });
  }

  return (
    <div
      className="relative ml-auto"
      ref={root}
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
        type="button"
        className="desk-button"
        ref={button}
        aria-controls={open ? id : undefined}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        更多 <ChevronDown size={13} />
      </button>
      {open && (
        <div
          id={id}
          role="group"
          aria-label="更多操作"
          className="glass-surface pgc-pop-in absolute right-0 top-full z-30 mt-1 grid max-h-[50dvh] w-56 max-w-[78vw] gap-1 overflow-auto whitespace-normal rounded-[var(--card-radius)] p-1.5 text-xs text-ink1 [&>button]:h-9 [&>button]:w-full [&>button]:justify-start [&>button]:gap-2 [&>button]:px-3"
        >
          <button type="button" className="desk-button" disabled={actingKey === pick.pick_id + ":ADD_WATCHLIST"}
            onClick={() => { close(); watch(); }}>
            <Star size={14} /> 加自选
          </button>
          <button type="button" className="desk-button" onClick={() => { close(); inspect(); }}>
            <LineChart size={14} /> 个股详情
          </button>
          <FollowToggleButton
            className="!rounded-[5px]"
            targetType="STOCK"
            targetKey={pick.symbol}
            targetName={pick.name}
            size="sm"
          />
          <button type="button" className="desk-button" onClick={() => { close(); ask(); }}>
            <MessageSquare size={14} /> 追问参谋
          </button>
          <DismissPick busy={actingKey === pick.pick_id + ":DISMISS"} dismiss={dismiss} />
        </div>
      )}
    </div>
  );
}
