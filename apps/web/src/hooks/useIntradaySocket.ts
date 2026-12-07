"use client";

import { useEffect, useRef } from "react";
import { WS_BASE } from "@/lib/api";
import {
  performLocalLogout,
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import {
  dispatchIntradayWsFrame,
  FORCE_LOGOUT_CLOSE_CODE,
  processIntradayWsClose,
} from "./intradaySocketHelpers";

export { dispatchIntradayWsFrame, processIntradayWsClose, shouldStopReconnectOnClose } from "./intradaySocketHelpers";

/** Real-time WebSocket client pushing live quotes, radar flashes, AI Sentinel cards & monitor rule alerts. */
export function useIntradaySocket(enabled = true) {
  const streamMode = useRealtimeTickStore((s) => s.streamMode);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? null);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setWsStatus = useRealtimeTickStore((s) => s.setWsStatus);
  const applyLiveTicks = useRealtimeTickStore((s) => s.applyLiveTicks);
  const pushLiveFlash = useRealtimeTickStore((s) => s.pushLiveFlash);
  const pushSentinel = useRealtimeTickStore((s) => s.pushSentinel);
  const pushRuleAlert = useRealtimeTickStore((s) => s.pushRuleAlert);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const lastToastRef = useRef<Record<string, number>>({});
  const forceLoggedOutRef = useRef(false);
  const prevAuthUserIdRef = useRef<string | null>(authUserId);
  const wsRef = useRef<WebSocket | null>(null);
  const activeSymbolRef = useRef<string>(activeSymbol);
  activeSymbolRef.current = activeSymbol;

  useEffect(() => {
    if (authUserId && authUserId !== prevAuthUserIdRef.current) {
      forceLoggedOutRef.current = false;
    }
    prevAuthUserIdRef.current = authUserId;

    if (!enabled || streamMode !== "LIVE") {
      setWsStatus(false, enabled ? "已暂停推送" : "已切换市场");
      return;
    }
    if (forceLoggedOutRef.current) {
      setWsStatus(false, "会话已下线");
      return;
    }

    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let alive = true;
    let localForceLoggedOut = false;

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
    };

    const triggerForceLogout = (reason: string) => {
      if (localForceLoggedOut) return;
      localForceLoggedOut = true;
      forceLoggedOutRef.current = true;
      clearReconnectTimer();
      setWsStatus(false, "会话已下线");
      performLocalLogout();
      pushToast({
        title: "会话已失效，请重新登录",
        description: reason,
        tone: "warn",
      });
    };

    const connect = () => {
      if (!alive || localForceLoggedOut || forceLoggedOutRef.current) return;
      try {
        const wsUrl = accessToken
          ? `${WS_BASE}/intraday-flash?token=${encodeURIComponent(accessToken)}`
          : `${WS_BASE}/intraday-flash`;
        ws = new WebSocket(wsUrl);
      } catch {
        setWsStatus(false);
        return;
      }

      ws.onopen = () => {
        if (alive && !localForceLoggedOut) {
          wsRef.current = ws;
          setWsStatus(true);
          const sym = activeSymbolRef.current.trim().toUpperCase();
          if (sym && ws) {
            try {
              ws.send(JSON.stringify({ type: "subscribe", symbols: [sym] }));
            } catch {
              // ignore initial subscribe send error
            }
          }
        }
      };

      ws.onmessage = (evt) => {
        if (!alive) return;
        const result = dispatchIntradayWsFrame(evt.data, {
          onSessionStatus: (label) => setWsStatus(true, label),
          onTicks: (ticks) => applyLiveTicks(ticks),
          onFlash: (event) => pushLiveFlash(event as never),
          onSentinel: (payload) => pushSentinel(payload),
          onRuleTriggered: (payload) => {
            const key = `${payload.rule_id}-${payload.symbol}`;
            const now = Date.now();
            pushRuleAlert({
              id: `ra-${now}-${payload.rule_id}`,
              ...payload,
              ts: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
            });
            if (!lastToastRef.current[key] || now - lastToastRef.current[key] > 45000) {
              lastToastRef.current[key] = now;
              pushToast({
                title: payload.severity === "danger" ? "止损预警触发" : "盯盘规则触发",
                description: payload.message,
                tone: payload.severity === "danger" ? "danger" : "warn",
              });
            }
          },
          onForceLogout: (reason) => {
            triggerForceLogout(reason);
            try {
              ws?.close(FORCE_LOGOUT_CLOSE_CODE, "force_logout");
            } catch {
              // ignore close errors
            }
          },
        });
        if (result === "force_logout") {
          clearReconnectTimer();
        }
      };

      ws.onclose = (evt) => {
        if (!alive) return;
        processIntradayWsClose({
          code: evt?.code,
          reason: evt?.reason,
          alreadyForceLoggedOut: localForceLoggedOut || forceLoggedOutRef.current,
          onForceLogout: triggerForceLogout,
          onDisconnected: () => setWsStatus(false, localForceLoggedOut ? "会话已下线" : undefined),
          scheduleReconnect: () => {
            clearReconnectTimer();
            reconnectTimer = window.setTimeout(connect, 4000);
          },
        });
      };

      ws.onerror = () => ws?.close();
    };

    const closeForUnload = () => {
      alive = false;
      clearReconnectTimer();
      wsRef.current = null;
      if (ws) {
        ws.onopen = null;
        ws.onmessage = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
        ws = null;
      }
    };

    window.addEventListener("pagehide", closeForUnload);
    connect();
    return () => {
      window.removeEventListener("pagehide", closeForUnload);
      closeForUnload();
    };
  }, [
    enabled,
    streamMode,
    authUserId,
    accessToken,
    setWsStatus,
    applyLiveTicks,
    pushLiveFlash,
    pushSentinel,
    pushRuleAlert,
    pushToast,
  ]);

  useEffect(() => {
    const ws = wsRef.current;
    const sym = activeSymbol.trim().toUpperCase();
    if (!enabled || streamMode !== "LIVE" || !ws || ws.readyState !== WebSocket.OPEN || !sym) {
      return;
    }
    try {
      ws.send(JSON.stringify({ type: "subscribe", symbols: [sym] }));
    } catch {
      // ignore send errors on closing socket
    }
  }, [activeSymbol, enabled, streamMode]);
}
