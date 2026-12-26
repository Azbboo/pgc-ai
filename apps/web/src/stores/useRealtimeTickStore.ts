"use client";

import { create } from "zustand";
import type { FlashEvent, LiveTick, RuleAlertItem, SentinelPushItem, StreamMode } from "@/types/terminal";

export interface TickFlashInfo {
  dir: "up" | "down";
  seq: number;
}

export interface RealtimeTickStore {
  streamMode: StreamMode;
  wsConnected: boolean;
  sessionLabel: string;
  liveTicks: Record<string, LiveTick>;
  tickFlash: Record<string, TickFlashInfo>;
  liveFlashes: FlashEvent[];
  sentinelPushes: SentinelPushItem[];
  ruleAlerts: RuleAlertItem[];

  setStreamMode: (mode: StreamMode) => void;
  setWsStatus: (connected: boolean, sessionLabel?: string) => void;
  applyLiveTicks: (ticks: LiveTick[]) => void;
  pushLiveFlash: (ev: FlashEvent) => void;
  pushSentinel: (item: SentinelPushItem) => void;
  pushRuleAlert: (alert: RuleAlertItem) => void;
  clearRuleAlerts: () => void;
}

/**
 * Isolated high-frequency market stream store.
 * Kept physically separate from useTerminalStore so 1-3s WebSocket tick updates
 * never trigger re-renders in layout, modal, or review panels.
 */
export const useRealtimeTickStore = create<RealtimeTickStore>()((set) => ({
  streamMode: "LIVE",
  wsConnected: false,
  sessionLabel: "实盘连接中",
  liveTicks: {},
  tickFlash: {},
  liveFlashes: [],
  sentinelPushes: [],
  ruleAlerts: [],

  setStreamMode: (mode) => set({ streamMode: mode }),
  setWsStatus: (connected, sessionLabel) =>
    set((st) => ({
      wsConnected: connected,
      sessionLabel: sessionLabel ?? st.sessionLabel,
    })),
  applyLiveTicks: (ticks) =>
    set((st) => {
      if (!ticks.length) return st;
      const next = { ...st.liveTicks };
      const nextFlash = { ...st.tickFlash };
      for (const t of ticks) {
        if (!t || typeof t.symbol !== "string" || !t.symbol || !Number.isFinite(t.price) || t.price <= 0)
          continue;
        const sym = t.symbol.toUpperCase();
        const prev = next[sym];
        if (prev?.trade_date && (!t.trade_date || t.trade_date < prev.trade_date)) continue;
        if (prev && t.trade_date === prev.trade_date) {
          if (t.is_snapshot && !prev.is_snapshot) continue;
          if (prev.synced_at && t.synced_at && Date.parse(prev.synced_at) >= Date.parse(t.synced_at))
            continue;
        }
        if (prev && !t.is_snapshot && t.price !== prev.price) {
          const prevSeq = st.tickFlash[sym]?.seq ?? 0;
          nextFlash[sym] = {
            dir: t.price > prev.price ? "up" : "down",
            seq: prevSeq + 1,
          };
        }
        next[sym] = t;
      }
      return { liveTicks: next, tickFlash: nextFlash };
    }),
  pushLiveFlash: (ev) =>
    set((st) => ({
      liveFlashes: [ev, ...st.liveFlashes.filter((x) => x.event_id !== ev.event_id)].slice(0, 30),
    })),
  pushSentinel: (item) =>
    set((st) => ({
      sentinelPushes: [item, ...st.sentinelPushes.filter((x) => x.id !== item.id)].slice(0, 8),
    })),
  pushRuleAlert: (alert) =>
    set((st) => ({
      ruleAlerts: [alert, ...st.ruleAlerts.filter((a) => a.message !== alert.message)].slice(0, 15),
    })),
  clearRuleAlerts: () => set({ ruleAlerts: [] }),
}));
