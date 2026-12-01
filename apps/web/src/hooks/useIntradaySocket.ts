"use client";

import { useEffect, useRef } from "react";
import { WS_BASE } from "@/lib/api";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";

/** Real-time WebSocket client pushing live quotes, radar flashes, AI Sentinel cards & monitor rule alerts. */
export function useIntradaySocket() {
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? null);
  const setWsStatus = useRealtimeTickStore((s) => s.setWsStatus);
  const applyLiveTicks = useRealtimeTickStore((s) => s.applyLiveTicks);
  const pushLiveFlash = useRealtimeTickStore((s) => s.pushLiveFlash);
  const pushSentinel = useRealtimeTickStore((s) => s.pushSentinel);
  const pushRuleAlert = useRealtimeTickStore((s) => s.pushRuleAlert);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const lastToastRef = useRef<Record<string, number>>({});

  useEffect(() => {
    if (streamMode !== "LIVE") {
      setWsStatus(false, "已暂停推送");
      return;
    }

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let alive = true;

    const connect = () => {
      if (!alive) return;
      try {
        // Re-handshake whenever authUserId changes so the HttpOnly cookie identity refreshes.
        void authUserId;
        ws = new WebSocket(`${WS_BASE}/intraday-flash`);
      } catch {
        setWsStatus(false);
        return;
      }

      ws.onopen = () => alive && setWsStatus(true);

      ws.onmessage = (evt) => {
        if (!alive) return;
        try {
          const msg = JSON.parse(String(evt.data));
          if (msg.type === "session_status" || msg.type === "heartbeat") {
            setWsStatus(true, String(msg.label || "盘中实时"));
          } else if (msg.type === "vwap_tick" && Array.isArray(msg.ticks)) {
            applyLiveTicks(msg.ticks);
          } else if (msg.type === "anomaly_flash" && msg.event) {
            pushLiveFlash(msg.event);
          } else if (msg.type === "sentinel_push") {
            pushSentinel({
              id: String(msg.id || Date.now()),
              symbol: String(msg.symbol || ""),
              title: String(msg.title || "盘中盯盘哨兵"),
              content: String(msg.content || ""),
              ts: String(msg.ts || ""),
            });
          } else if (msg.type === "rule_triggered") {
            const key = `${msg.rule_id}-${msg.symbol}`;
            const now = Date.now();
            pushRuleAlert({
              id: `ra-${now}-${msg.rule_id}`,
              rule_id: String(msg.rule_id || ""),
              symbol: String(msg.symbol || ""),
              name: String(msg.name || ""),
              severity: msg.severity === "danger" ? "danger" : "gold",
              live_price: Number(msg.live_price || 0),
              live_pct: Number(msg.live_pct || 0),
              message: String(msg.message || ""),
              ts: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
            });
            if (!lastToastRef.current[key] || now - lastToastRef.current[key] > 45000) {
              lastToastRef.current[key] = now;
              pushToast({
                title: msg.severity === "danger" ? "止损预警触发" : "盯盘规则触发",
                description: String(msg.message || ""),
                tone: msg.severity === "danger" ? "danger" : "warn",
              });
            }
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onclose = () => {
        if (!alive) return;
        setWsStatus(false);
        reconnectTimer = window.setTimeout(connect, 4000);
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      alive = false;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      }
    };
  }, [
    streamMode,
    authUserId,
    setWsStatus,
    applyLiveTicks,
    pushLiveFlash,
    pushSentinel,
    pushRuleAlert,
    pushToast,
  ]);
}
