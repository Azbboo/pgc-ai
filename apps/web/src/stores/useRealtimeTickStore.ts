"use client";

import { create } from "zustand";
import type { ApiUsFlowEventItem, ApiUsQuoteBundleResponse } from "@pgc-ai/api-contract";
import type { FlashEvent, LiveTick, RuleAlertItem, SentinelPushItem, StreamMode } from "@/types/terminal";

export interface TickFlashInfo {
  dir: "up" | "down";
  seq: number;
}

export interface UsSessionStatus {
  session: string;
  session_label_cn: string;
  is_trading_day: boolean;
  is_market_open: boolean;
  is_extended_hours: boolean;
  is_dst: boolean;
  timezone_abbr: string;
  trade_date: string;
  et_time_str: string;
  bjt_time_str: string;
}

export interface UsDelayMeta {
  isDelayed: boolean;
  delayMinutes: number;
  sourceMode: string;
}

export interface UsRuleAlertItem {
  id: string;
  rule_id: string;
  symbol: string;
  underlying_symbol?: string;
  name: string;
  rule_type: string;
  threshold: number;
  price?: number | null;
  iv?: number | null;
  message: string;
  triggered_at: string;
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

  usWsConnected: boolean;
  usSession: UsSessionStatus | null;
  usDelayMeta: UsDelayMeta;
  usTicks: Record<string, ApiUsQuoteBundleResponse>;
  usTickFlash: Record<string, TickFlashInfo>;
  usFlowEvents: ApiUsFlowEventItem[];
  usRuleAlerts: UsRuleAlertItem[];

  setStreamMode: (mode: StreamMode) => void;
  setWsStatus: (connected: boolean, sessionLabel?: string) => void;
  applyLiveTicks: (ticks: LiveTick[]) => void;
  pushLiveFlash: (ev: FlashEvent) => void;
  pushSentinel: (item: SentinelPushItem) => void;
  pushRuleAlert: (alert: RuleAlertItem) => void;
  clearRuleAlerts: () => void;

  setUsWsStatus: (
    connected: boolean,
    opts?: {
      session?: UsSessionStatus | null;
      isDelayed?: boolean;
      delayMinutes?: number;
      sourceMode?: string;
    }
  ) => void;
  applyUsTick: (tick: ApiUsQuoteBundleResponse) => void;
  pushUsFlowEvent: (ev: ApiUsFlowEventItem) => void;
  pushUsRuleAlert: (alert: UsRuleAlertItem) => void;
  clearUsRuleAlerts: () => void;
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

  usWsConnected: false,
  usSession: null,
  usDelayMeta: { isDelayed: true, delayMinutes: 15, sourceMode: "starter_delayed" },
  usTicks: {},
  usTickFlash: {},
  usFlowEvents: [],
  usRuleAlerts: [],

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

  setUsWsStatus: (connected, opts) =>
    set((st) => ({
      usWsConnected: connected,
      usSession: opts?.session !== undefined ? opts.session : st.usSession,
      usDelayMeta: {
        isDelayed: opts?.isDelayed ?? st.usDelayMeta.isDelayed,
        delayMinutes: opts?.delayMinutes ?? st.usDelayMeta.delayMinutes,
        sourceMode: opts?.sourceMode ?? st.usDelayMeta.sourceMode,
      },
    })),
  applyUsTick: (tick) =>
    set((st) => {
      const sym = tick.symbol.toUpperCase();
      if (!sym) return st;
      const prev = st.usTicks[sym];
      if (prev?.updated_ts_ms && (tick.updated_ts_ms ?? 0) < prev.updated_ts_ms) return st;
      const nextFlash = { ...st.usTickFlash };
      if (prev && Number.isFinite(tick.price) && tick.price !== prev.price) {
        const prevSeq = st.usTickFlash[sym]?.seq ?? 0;
        nextFlash[sym] = {
          dir: tick.price > prev.price ? "up" : "down",
          seq: prevSeq + 1,
        };
      }
      return {
        usTicks: { ...st.usTicks, [sym]: tick },
        usTickFlash: nextFlash,
        usDelayMeta: {
          isDelayed: tick.is_delayed ?? st.usDelayMeta.isDelayed,
          delayMinutes: tick.delay_minutes ?? st.usDelayMeta.delayMinutes,
          sourceMode: tick.source_mode ?? st.usDelayMeta.sourceMode,
        },
      };
    }),
  pushUsFlowEvent: (ev) =>
    set((st) => ({
      usFlowEvents: [ev, ...st.usFlowEvents.filter((x) => x.event_id !== ev.event_id)].slice(0, 60),
    })),
  pushUsRuleAlert: (alert) =>
    set((st) => ({
      usRuleAlerts: [
        alert,
        ...st.usRuleAlerts.filter((a) => a.id !== alert.id && a.message !== alert.message),
      ].slice(0, 20),
    })),
  clearUsRuleAlerts: () => set({ usRuleAlerts: [] }),
}));
